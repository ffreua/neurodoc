/*
 * Escalas clínicas do atendimento (`templates/exams/scales.html`).
 *
 * A gaveta tem dois estados: o catálogo (busca e cartões por subárea) e uma
 * escala aberta. O total é recalculado no navegador só para o médico ver o
 * número enquanto pontua — quem grava é o servidor (`exams.scoring`), e é o
 * valor dele que entra no prontuário. As duas contas seguem as mesmas
 * regras: média dos itens que dividem grupo (lados da SARA), alternativas que
 * contam como um item (ALSFRS-R 5a/5b), itens sem pontos fora do total,
 * subtotais por domínio e escalas sem soma (perfil de subtestes, EDSS).
 */
(function () {
    'use strict';

    var gaveta = document.getElementById('nd-escalas');
    var forms = Array.prototype.slice.call(document.querySelectorAll('.nd-scale-form'));
    if (!gaveta || !forms.length) return;
    var catalogo = gaveta.querySelector('[data-nd-catalogo]');

    /* ------------------------------------------- catálogo e escala aberta */

    function mostrarCatalogo() {
        forms.forEach(function (form) { form.hidden = true; });
        if (catalogo) catalogo.hidden = false;
    }

    function abrirEscala(id) {
        var alvo = document.getElementById(id);
        if (!alvo) { mostrarCatalogo(); return; }
        forms.forEach(function (form) { form.hidden = form !== alvo; });
        if (catalogo) catalogo.hidden = true;
        var corpo = gaveta.querySelector('.modal-body');
        if (corpo) corpo.scrollTop = 0;
    }

    document.addEventListener('click', function (event) {
        var abrir = event.target.closest('[data-nd-escala-abrir]');
        if (abrir) { abrirEscala(abrir.getAttribute('data-nd-escala-abrir')); return; }
        if (event.target.closest('[data-nd-escala-catalogo]') || event.target.closest('[data-nd-escala-voltar]')) {
            mostrarCatalogo();
        }
    });

    /* Busca sem acento e sem caixa: "atax" acha a SARA, "cefaleia" acha a
     * subárea inteira pela descrição. */
    function normaliza(texto) {
        return (texto || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '');
    }

    var areaAtual = '';
    function filtrar() {
        var busca = gaveta.querySelector('[data-nd-escala-busca]');
        var termo = normaliza(busca ? busca.value : '').trim();
        var algum = false;
        gaveta.querySelectorAll('[data-nd-area-grupo]').forEach(function (grupo) {
            var visiveis = 0;
            var naArea = !areaAtual || grupo.getAttribute('data-nd-area-grupo') === areaAtual;
            grupo.querySelectorAll('.nd-escala-cartao').forEach(function (cartao) {
                var bate = naArea && (!termo || normaliza(cartao.getAttribute('data-nd-busca')).indexOf(termo) !== -1);
                cartao.hidden = !bate;
                if (bate) visiveis += 1;
            });
            grupo.hidden = visiveis === 0;
            if (visiveis) algum = true;
        });
        var vazio = gaveta.querySelector('[data-nd-escala-vazio]');
        if (vazio) vazio.hidden = algum;
    }

    var campoBusca = gaveta.querySelector('[data-nd-escala-busca]');
    if (campoBusca) campoBusca.addEventListener('input', filtrar);
    gaveta.querySelectorAll('.nd-area-filtro').forEach(function (botao) {
        botao.addEventListener('click', function () {
            areaAtual = botao.getAttribute('data-nd-area') || '';
            gaveta.querySelectorAll('.nd-area-filtro').forEach(function (outro) {
                var ativo = outro === botao;
                outro.classList.toggle('btn-primary', ativo);
                outro.classList.toggle('btn-light', !ativo);
                outro.setAttribute('aria-pressed', ativo ? 'true' : 'false');
            });
            filtrar();
        });
    });

    /* ------------------------------------------------------- cada escala */

    function valorDoItem(item) {
        var marcado = item.querySelector('input[type="radio"]:checked');
        if (marcado) return parseFloat(marcado.value);
        var numero = item.querySelector('input[type="number"]');
        if (numero && numero.value !== '') {
            var v = parseFloat(String(numero.value).replace(',', '.'));
            return isNaN(v) ? null : v;
        }
        return null;
    }

    function limparItem(item) {
        if (!item) return;
        item.querySelectorAll('input[type="radio"]').forEach(function (radio) { radio.checked = false; });
        item.querySelectorAll('input[type="number"]').forEach(function (campo) { campo.value = ''; });
    }

    function bandFor(bands, total) {
        for (var i = 0; i < bands.length; i++) {
            var band = bands[i];
            if (band.min !== undefined && band.min !== null && total < band.min) continue;
            if (band.max !== undefined && band.max !== null && total > band.max) continue;
            return band.label || '';
        }
        return '';
    }

    function formata(numero) {
        return String(Math.round(numero * 100) / 100).replace('.', ',');
    }

    function lerJson(form, atributo) {
        try { return JSON.parse(form.getAttribute(atributo) || '[]'); } catch (err) { return []; }
    }

    forms.forEach(function (form) {
        var totalEl = form.querySelector('[data-nd-total]');
        var bandEl = form.querySelector('[data-nd-band]');
        var dominiosEl = form.querySelector('[data-nd-dominios-saida]');
        var barra = form.querySelector('[data-nd-progresso]');
        var barraTexto = form.querySelector('[data-nd-progresso-texto]');
        var max = form.getAttribute('data-nd-max');
        var calculo = form.getAttribute('data-nd-calculo') || 'soma';
        var principal = form.getAttribute('data-nd-principal') || '';
        var bands = lerJson(form, 'data-nd-bands');
        var dominios = lerJson(form, 'data-nd-dominios');
        var itens = Array.prototype.slice.call(form.querySelectorAll('[data-nd-item]'));

        function recalc() {
            var grupos = {};
            var grupoDominio = {};
            var respondidas = {};
            var esperadas = {};
            var valores = {};
            itens.forEach(function (item) {
                var codigo = item.getAttribute('data-nd-item');
                var valor = valorDoItem(item);
                item.classList.toggle('is-respondido', valor !== null);
                valores[codigo] = valor;
                if (item.hasAttribute('data-nd-sem-pontos')) return;
                var unidade = item.getAttribute('data-nd-exclusivo') || codigo;
                esperadas[unidade] = true;
                if (valor === null) return;
                respondidas[unidade] = true;
                var chave = item.getAttribute('data-nd-group') || codigo;
                (grupos[chave] = grupos[chave] || []).push(valor);
                var dominio = item.getAttribute('data-nd-dominio');
                if (dominio) grupoDominio[chave] = dominio;
            });
            var nEsperadas = Object.keys(esperadas).length;
            var nRespondidas = Object.keys(respondidas).length;
            var completa = nEsperadas > 0 && nRespondidas === nEsperadas;

            if (barra) barra.style.width = (nEsperadas ? Math.round(100 * nRespondidas / nEsperadas) : 0) + '%';
            if (barraTexto) barraTexto.textContent = nRespondidas + ' de ' + nEsperadas + ' itens';

            var somaDominios = {};
            var total = null;
            if (calculo === 'soma' && Object.keys(grupos).length) {
                total = 0;
                Object.keys(grupos).forEach(function (chave) {
                    var bucket = grupos[chave];
                    var media = bucket.reduce(function (a, b) { return a + b; }, 0) / bucket.length;
                    total += media;
                    if (grupoDominio[chave]) {
                        somaDominios[grupoDominio[chave]] = (somaDominios[grupoDominio[chave]] || 0) + media;
                    }
                });
            }

            if (calculo === 'soma') {
                totalEl.textContent = total === null ? '—' : formata(total) + (max ? '/' + max : '');
                bandEl.textContent = total === null ? '' : (completa ? bandFor(bands, total) : 'Parcial — faltam itens');
            } else {
                var v = valores[principal];
                totalEl.textContent = (v === null || v === undefined) ? '—' : formata(v);
                bandEl.textContent = (completa || !nRespondidas) ? '' : 'Parcial — faltam itens';
            }
            if (dominiosEl) {
                dominiosEl.textContent = dominios.map(function (d) {
                    var s = somaDominios[d.code];
                    return d.label + ' ' + (s === undefined ? '—' : formata(s)) + (d.max ? '/' + d.max : '');
                }).join(' · ');
            }
            form.dispatchEvent(new CustomEvent('nd:escala-recalculada', {
                bubbles: true, detail: { valores: valores, completa: completa },
            }));
        }

        /* Alternativas (ALSFRS-R 5a sem e 5b com gastrostomia): um seletor
         * acima da primeira; só a escolhida aparece, e trocar limpa a outra
         * — o servidor recusa as duas respondidas. */
        var porGrupo = {};
        itens.forEach(function (item) {
            var grupo = item.getAttribute('data-nd-exclusivo');
            if (grupo) (porGrupo[grupo] = porGrupo[grupo] || []).push(item);
        });
        Object.keys(porGrupo).forEach(function (grupo) {
            var lista = porGrupo[grupo];
            if (lista.length < 2) return;
            var seletor = document.createElement('div');
            seletor.className = 'nd-alternativas';
            seletor.setAttribute('role', 'group');
            seletor.setAttribute('aria-label', 'Escolha a alternativa que se aplica');
            function mostrarAlternativa(alvo, limparOutras) {
                lista.forEach(function (item) {
                    var ativo = item === alvo;
                    item.hidden = !ativo;
                    if (!ativo && limparOutras) limparItem(item);
                });
                Array.prototype.forEach.call(seletor.children, function (botao) {
                    var ativo = botao._ndItem === alvo;
                    botao.classList.toggle('btn-primary', ativo);
                    botao.classList.toggle('btn-light', !ativo);
                    botao.setAttribute('aria-pressed', ativo ? 'true' : 'false');
                });
            }
            lista.forEach(function (item) {
                var botao = document.createElement('button');
                botao.type = 'button';
                botao.className = 'btn btn-sm btn-light';
                var titulo = item.querySelector('legend');
                botao.textContent = titulo ? titulo.textContent.trim() : item.getAttribute('data-nd-item');
                botao._ndItem = item;
                botao.addEventListener('click', function () { mostrarAlternativa(item, true); recalc(); });
                seletor.appendChild(botao);
            });
            lista[0].parentNode.insertBefore(seletor, lista[0]);
            var escolhido = lista.filter(function (item) { return valorDoItem(item) !== null; })[0] || lista[0];
            mostrarAlternativa(escolhido, false);
        });

        form.addEventListener('change', recalc);
        form.addEventListener('input', recalc);
        form.addEventListener('click', function (event) {
            var botao = event.target.closest('[data-nd-item-limpar]');
            if (!botao) return;
            limparItem(botao.closest('[data-nd-item]'));
            recalc();
        });
        recalc();
    });

    /* ----------------------------------------------- EDSS: a sugestão
     * A regra mora no servidor (`exams.edss.sugerir`); a tela pergunta a cada
     * mudança e mostra o passo, a regra aplicada e os alertas. O passo
     * registrado é o que o médico escolhe — "Usar este passo" só marca a
     * opção para ele conferir. */
    forms.forEach(function (form) {
        var caixa = form.querySelector('[data-nd-edss-sugestao]');
        if (!caixa) return;
        var texto = caixa.querySelector('[data-nd-edss-texto]');
        var regra = caixa.querySelector('[data-nd-edss-regra]');
        var alertas = caixa.querySelector('[data-nd-edss-alertas]');
        var usar = caixa.querySelector('[data-nd-edss-usar]');
        var principal = form.getAttribute('data-nd-principal') || '';
        var pedido = 0;
        var passoSugerido = null;

        function mostrar(sugestao) {
            alertas.textContent = '';
            if (!sugestao) {
                passoSugerido = null;
                texto.textContent = 'Preencha os sistemas funcionais e a deambulação.';
                regra.textContent = '';
                if (usar) usar.hidden = true;
                return;
            }
            passoSugerido = sugestao.passo;
            texto.textContent = 'Passo sugerido: ' + String(sugestao.passo.toFixed(1)).replace('.', ',');
            regra.textContent = sugestao.regra || '';
            (sugestao.alertas || []).forEach(function (frase) {
                var li = document.createElement('li');
                li.textContent = frase;
                alertas.appendChild(li);
            });
            if (usar) {
                usar.hidden = false;
                usar.textContent = 'Usar ' + String(sugestao.passo.toFixed(1)).replace('.', ',');
            }
        }

        form.addEventListener('nd:escala-recalculada', function (event) {
            var valores = event.detail.valores || {};
            var consulta = new URLSearchParams();
            Object.keys(valores).forEach(function (codigo) {
                if (codigo !== principal && valores[codigo] !== null) consulta.set(codigo, valores[codigo]);
            });
            var meu = ++pedido;
            fetch(caixa.getAttribute('data-nd-url') + '?' + consulta.toString(), {
                credentials: 'same-origin', headers: { 'Accept': 'application/json' },
            }).then(function (resposta) {
                return resposta.ok ? resposta.json() : { sugestao: null };
            }).then(function (dados) {
                if (meu === pedido) mostrar(dados.sugestao);
            }).catch(function () {
                if (meu === pedido) mostrar(null);
            });
        });

        if (usar) {
            usar.addEventListener('click', function () {
                if (passoSugerido === null) return;
                var item = form.querySelector('[data-nd-item="' + principal + '"]');
                if (!item) return;
                item.querySelectorAll('input[type="radio"]').forEach(function (radio) {
                    radio.checked = parseFloat(radio.value) === passoSugerido;
                });
                form.dispatchEvent(new Event('change', { bubbles: true }));
                item.scrollIntoView({ block: 'nearest' });
            });
        }
        form.dispatchEvent(new Event('change', { bubbles: true }));
    });

    mostrarCatalogo();
})();
