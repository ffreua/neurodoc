import fcntl
import os
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.db import connections
from django.db.migrations.executor import MigrationExecutor
from kombu import Connection
from redis import Redis


MIGRATION_LOCK = 72654001


def wait_until(check, label, seconds=900):
    deadline = time.monotonic() + seconds
    delay = 1
    while time.monotonic() < deadline:
        try:
            if check():
                return
        except Exception:
            pass
        time.sleep(delay)
        delay = min(delay * 1.5, 10)
    raise RuntimeError(f'Dependency timeout: {label}')


def database_ready():
    with connections['default'].cursor() as cursor:
        cursor.execute('SELECT 1')
        return cursor.fetchone()[0] == 1


def schema_ready():
    executor = MigrationExecutor(connections['default'])
    targets = executor.loader.graph.leaf_nodes()
    return not executor.migration_plan(targets)


def broker_ready():
    with Connection(settings.CELERY_BROKER_URL, connect_timeout=5) as broker:
        broker.ensure_connection(max_retries=0)
    return True


def redis_ready():
    client = Redis.from_url(settings.CELERY_RESULT_BACKEND,
                            socket_connect_timeout=5, socket_timeout=5)
    try:
        return client.ping()
    finally:
        client.close()


def wait_dependencies():
    wait_until(database_ready, 'database')
    wait_until(schema_ready, 'schema')
    wait_until(broker_ready, 'broker')
    wait_until(redis_ready, 'redis')


def migrate_release():
    """Aplica as migrações, pela conexão do dono do banco, sob trava.

    Roda **só** no serviço `migrate` da pilha, uma tarefa que sobe, migra e
    termina (auditoria de 2026-11-11). Até ali quem migrava era o próprio
    `app`, e por isso ele guardava a senha de `neurodoc_owner` a vida
    inteira — o processo exposto à internet com a credencial capaz de
    desligar a imutabilidade da trilha de auditoria. Agora o `app` só
    espera o esquema ficar pronto (`prepare_release`).
    """
    if 'migrations' not in settings.DATABASES:
        raise RuntimeError('Migration credential is unavailable')
    connection = connections['migrations']

    def lock_available():
        with connection.cursor() as cursor:
            cursor.execute('SELECT pg_try_advisory_lock(%s)', [MIGRATION_LOCK])
            return cursor.fetchone()[0]

    wait_until(lock_available, 'migration lock')
    try:
        # call_command uses the same Django connection alias holding the lock.
        call_command('migrate', database='migrations', interactive=False,
                     verbosity=0)
        # O catálogo de escalas vai às clínicas existentes a cada publicação
        # (`exams.loader.sincronizar_escalas`), pela conexão da aplicação e
        # ainda sob a trava: um texto corrigido no YAML chega a todas.
        from exams.loader import sincronizar_escalas

        sincronizar_escalas()
    finally:
        with connection.cursor() as cursor:
            cursor.execute('SELECT pg_advisory_unlock(%s)', [MIGRATION_LOCK])
        connection.close()


def prepare_release():
    """O que o `app` faz ao subir: espera o banco migrado e publica os estáticos.

    Sem a credencial do dono, o `app` não migra — espera o serviço
    `migrate` terminar, como o worker já esperava. Na atualização sem parada
    (`start-first`) a cópia antiga continua atendendo enquanto isso, o mesmo
    que acontecia quando a nova migrava.
    """
    wait_until(schema_ready, 'schema')
    prepare_staticfiles()
    # Catalogo clinico: a instalacao nova sobe com CID-10, e nao esperando
    # que alguem lembre de um comando. Guardado por estado -- se ja houver
    # release ativo, nao faz nada -- entao repetir a subida nao repete a
    # importacao. Ver `catalogs/provisioning.py`.
    from catalogs.provisioning import ensure_cid10

    ensure_cid10()
    # E a CID-11 (1.44), da planilha da OMS que vem no repositório. Mesma
    # guarda por estado; a leitura leva uns dez segundos, uma vez.
    from catalogs.cid import ensure_cid11

    ensure_cid11()


#: Rótulos de versão que não identificam uma versão. Uma versão publicada
#: recebe o SHA do commit e é imutável: coletar de novo seria trabalho à toa
#: e, pior, mexeria em arquivo que instâncias já em execução estão servindo.
#: Estes aqui se repetem a cada reconstrução local e por isso não servem de
#: chave de cache.
MUTABLE_RELEASE_IDS = frozenset({'dev', 'local', ''})


def _release_is_mutable():
    return (settings.RELEASE_ID or '') in MUTABLE_RELEASE_IDS


def prepare_staticfiles():
    root = Path('/data/staticfiles')
    root.mkdir(parents=True, exist_ok=True)
    target = Path(settings.STATIC_ROOT)
    if root not in target.parents:
        raise RuntimeError('Invalid static root')
    with (root / '.collectstatic.lock').open('a') as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        if target.exists():
            marker = target / '.ready'
            if marker.is_file() and marker.read_text() == settings.RELEASE_ID:
                if not _release_is_mutable():
                    return
                # `RELEASE_ID=dev` não identifica uma versão: é o mesmo rótulo
                # em toda reconstrução da imagem local. A saída antecipada
                # acima — correta para uma versão publicada, que é imutável e
                # já está no volume — congelava o JS e o CSS do primeiro
                # `collectstatic` para sempre. A imagem trazia o arquivo novo,
                # o volume continuava servindo o velho, e a correção parecia
                # não ter efeito nenhum no navegador.
                shutil.rmtree(target)
            else:
                raise RuntimeError('Existing static release is incomplete')
        stage = root / f'.staging-{uuid.uuid4().hex}'
        stage.mkdir(mode=0o750)
        try:
            environment = dict(os.environ, STATIC_PREPARATION_ROOT=str(stage))
            subprocess.run([sys.executable, 'manage.py', 'collectstatic',
                            '--clear', '--noinput', '--verbosity=0'],
                           cwd=settings.BASE_DIR, env=environment, check=True)
            (stage / '.ready').write_text(settings.RELEASE_ID)
            target.parent.mkdir(parents=True, exist_ok=True)
            os.rename(stage, target)
        finally:
            if stage.exists():
                shutil.rmtree(stage)


def app_ready():
    return (database_ready() and schema_ready()
            and (Path(settings.STATIC_ROOT) / '.ready').is_file())
