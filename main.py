import hashlib
import json
import os
import re
import sys
import time
import traceback
import unicodedata
import uuid
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse


try:
    from playwright.sync_api import sync_playwright, Error as PlaywrightError
except ImportError:
    sync_playwright = None
    PlaywrightError = Exception

URL_FORMS = "https://forms.gle/ftf2GbJbaAEzYopt6"

TEMPO_ENTRE_CELULAS = 0.5

TEMPO_ENTRE_TAREFAS = 0.5

TEMPO_FINAL = 1.5

MANTER_GOOGLEFORMS_ABERTO = True

NAVEGADOR_CANAL = "msedge"

PASSOS_MOVIMENTO_MOUSE = 25

ATRASO_DIGITACAO_MS = 60

TIMEOUT_SEGUNDOS = 20


PERGUNTAS_DO_FORMULARIO = {
    "tarefa": "Nome da tarefa",
    "tempo_medio": "Tempo médio para duração da tarefa",
    "descricao": "Descrição da tarefa",
    "realizacoes": "A tarefa vai ser realizada quantas vezes",
    "status": "Status da tarefa",
    "ajuda_externa": "Você tem alguma ajuda externa?",
    "urgencia": "Urgência da tarefa"
}

SEQUENCIA_PREENCHIMENTO = [
    "tarefa", "descricao", "realizacoes", "status",
    "ajuda_externa", "tempo_medio", "urgencia"
]

OPCOES_REALIZACOES = [1, 2, 3, 4, 5]
OPCAO_REALIZACOES_MAIS_5 = "Mais de 5"
OPCOES_TEMPO_MEDIO = {
    10: "10 min",
    30: "30 min",
    60: "1 h",
    90: "1 h 30 min",
    120: "2 h",
    150: "2 h 30 min",
}
OPCAO_TEMPO_3_H_OU_MAIS = "3 h ou mais"

STATUS_PERMITIDOS = ["Não iniciada", "Em execução", "Concluída"]

TAREFAS_PARA_CADASTRAR = [
    {
        "tarefa": "Finalizar relatório",
        "tempo_medio": "2 horas",
        "descricao": "Documentação",
        "realizacoes": 1,
        "status": "Em execução",
        "ajuda_externa": "Não",
        "urgencia": 5
    },
    {
        "tarefa": "Revisar projeto",
        "tempo_medio": "1 hora",
        "descricao": "Revisão técnica",
        "realizacoes": 1,
        "status": "Não iniciada",
        "ajuda_externa": "Sim",
        "urgencia": 3
    }
]

ROTULOS = {
    "tarefa": "Tarefa",
    "tempo_medio": "Tempo médio",
    "descricao": "Tipo/descrição",
    "realizacoes": "Realizadas quantas vezes",
    "status": "Status da tarefa",
    "ajuda_externa": "Ajuda externa",
    "urgencia": "Urgência"
}

CAMPOS = list(ROTULOS.keys())

JS_CURSOR_VISIVEL = """
(() => {
  function garantirCursor() {
    let c = document.getElementById('__cursor_automacao');
    if (!c) {
      c = document.createElement('div');
      c.id = '__cursor_automacao';
      c.style.cssText = 'position:fixed;z-index:2147483647;width:20px;height:20px;' +
        'border-radius:50%;background:rgba(230,30,30,0.8);border:2px solid #fff;' +
        'box-shadow:0 0 8px rgba(0,0,0,0.6);pointer-events:none;left:0;top:0;' +
        'transform:translate(-50%,-50%);';
      (document.documentElement || document.body).appendChild(c);
    }
    return c;
  }
  document.addEventListener('mousemove', (e) => {
    const c = garantirCursor();
    c.style.left = e.clientX + 'px';
    c.style.top = e.clientY + 'px';
  }, true);
  document.addEventListener('mousedown', () => {
    garantirCursor().style.background = 'rgba(30,60,230,0.9)';
  }, true);
  document.addEventListener('mouseup', () => {
    garantirCursor().style.background = 'rgba(230,30,30,0.8)';
  }, true);
})();
"""


class ErroAutomacao(Exception):

    def __init__(self, etapa, mensagem):
        super().__init__(mensagem)
        self.etapa = etapa
        self.mensagem = mensagem


def exibir_erro(erro):
    print("")
    print(f"[ERRO] Etapa: {erro.etapa}")
    for linha in str(erro.mensagem).splitlines():
        print(f"       {linha}")
    print("       As respostas já enviadas e registradas foram preservadas.")



class Contexto:

    def __init__(self, url, caminho_registro, registro):
        self.url = url
        self.caminho_registro = caminho_registro
        self.registro = registro
        self.playwright = None
        self.navegador = None
        self.contexto_navegador = None
        self.pagina = None


def sem_acento(texto):
    decomposto = unicodedata.normalize("NFD", str(texto))
    limpo = "".join(c for c in decomposto if unicodedata.category(c) != "Mn")
    return limpo.casefold().strip()


def converter_inteiro_nao_negativo(valor):
    if isinstance(valor, bool):
        return None, "informe um número inteiro não negativo (0, 1, 2...)."
    if isinstance(valor, int):
        numero = valor
    elif isinstance(valor, float):
        if not valor.is_integer():
            return None, "informe um número inteiro, sem casas decimais."
        numero = int(valor)
    elif isinstance(valor, str):
        texto = valor.strip()
        if not re.fullmatch(r"\d+", texto):
            return None, "informe apenas números inteiros não negativos (0, 1, 2...)."
        numero = int(texto)
    else:
        return None, "informe um número inteiro não negativo (0, 1, 2...)."
    if numero < 0:
        return None, "o valor não pode ser negativo."
    return numero, None



def converter_realizacoes(valor):
    if sem_acento(valor) == sem_acento(OPCAO_REALIZACOES_MAIS_5):
        return OPCAO_REALIZACOES_MAIS_5, None
    numero, erro = converter_inteiro_nao_negativo(valor)
    if erro:
        return None, erro
    if numero > max(OPCOES_REALIZACOES):
        return OPCAO_REALIZACOES_MAIS_5, None
    if numero not in OPCOES_REALIZACOES:
        opcoes = ", ".join(str(o) for o in OPCOES_REALIZACOES)
        return None, f"informe uma quantidade entre {opcoes} ou maior que 5."
    return numero, None



def normalizar_tempo_medio(valor):
    texto = str(valor or "").strip()
    rotulos = list(OPCOES_TEMPO_MEDIO.values()) + [OPCAO_TEMPO_3_H_OU_MAIS]
    for rotulo in rotulos:
        if sem_acento(texto) == sem_acento(rotulo):
            return rotulo

    partes = re.findall(
        r"(\d+(?:[.,]\d+)?)\s*(horas?|hrs?|h|minutos?|mins?|min)",
        sem_acento(texto),
    )
    total_minutos = 0.0
    for quantidade, unidade in partes:
        quantidade = float(quantidade.replace(",", "."))
        total_minutos += quantidade * 60 if unidade.startswith(("h", "hr")) else quantidade
    if partes and total_minutos >= 180:
        return OPCAO_TEMPO_3_H_OU_MAIS
    if partes and total_minutos in OPCOES_TEMPO_MEDIO:
        return OPCOES_TEMPO_MEDIO[int(total_minutos)]
    return texto


def normalizar_status(valor):
    chave = sem_acento(valor)
    for status in STATUS_PERMITIDOS:
        if sem_acento(status) == chave:
            return status
    return None



def normalizar_ajuda(valor):
    chave = sem_acento(valor)
    if chave in ("sim", "s"):
        return "Sim"
    if chave in ("nao", "n"):
        return "Não"
    if re.search(r"\b(?:talvez|possivelmente|depende|nao sei|nao tenho certeza|gostaria|preciso|necessito|queria)\b", chave):
        return None

    termos_ajuda = r"(?:ajud\w*|apoio|assistencia|auxilio|suporte)"
    negacao = re.search(
        rf"\b(?:nao|sem|nenhuma?|ninguem)\b[^.!?;,]{{0,50}}\b{termos_ajuda}\b"
        rf"|\b{termos_ajuda}\b[^.!?;,]{{0,20}}\b(?:nenhum[ao]?|ninguem)\b"
        r"|\b(?:sozinh[oa]s?|por conta propria)\b",
        chave,
    )
    if negacao:
        restante = chave[:negacao.start()] + chave[negacao.end():]
        if re.search(rf"\b{termos_ajuda}\b", restante):
            return None
        return "Não"
    if re.search(rf"\b{termos_ajuda}\b", chave):
        return "Sim"
    return None


def converter_urgencia(valor):
    numero, erro = converter_inteiro_nao_negativo(valor)
    if erro or numero < 1 or numero > 5:
        return None, "a urgência deve ser um número inteiro de 1 a 5."
    return numero, None


def validar_dados_tarefa(dados):
    
    erros = []
    if not isinstance(dados, dict):
        return None, ["o item da lista não é um dicionário { ... }."]


    nome = str(dados.get("tarefa") or "").strip()
    if not nome:
        erros.append("'tarefa': o nome da tarefa é obrigatório.")


    tempo_medio = normalizar_tempo_medio(dados.get("tempo_medio"))
    if not tempo_medio:
        erros.append("'tempo_medio': informe o tempo médio (ex.: '2 horas').")


    descricao = str(dados.get("descricao") or "").strip()
    if not descricao:
        erros.append("'descricao': informe o tipo/descrição.")


    realizacoes, erro = converter_realizacoes(dados.get("realizacoes", 1))
    if erro:
        erros.append(f"'realizacoes': {erro}")


    status = normalizar_status(dados.get("status", ""))
    if status is None:
        erros.append("'status': use um destes valores: " + ", ".join(STATUS_PERMITIDOS) + ".")


    ajuda = normalizar_ajuda(dados.get("ajuda_externa", ""))
    if ajuda is None:
        erros.append("'ajuda_externa': use 'Sim' ou 'Não'.")


    urgencia, erro = converter_urgencia(dados.get("urgencia"))
    if erro:
        erros.append(f"'urgencia': {erro}")


    if erros:
        return None, erros


    return {
        "tarefa": nome,
        "tempo_medio": tempo_medio,
        "descricao": descricao,
        "realizacoes": realizacoes,
        "status": status,
        "ajuda_externa": ajuda,
        "urgencia": urgencia
    }, []






def definir_caminho_registro(url):
    """O registro fica na pasta deste arquivo, um por formulário."""
    resumo = hashlib.sha1(url.encode("utf-8")).hexdigest()[:8]
    pasta = Path(__file__).resolve().parent
    return pasta / f"registro_forms_{resumo}.json"




def carregar_registro(caminho_registro, url):
    """Lê o registro de tarefas já enviadas (ou cria um vazio em memória)."""
    etapa = "Ler o registro de tarefas já enviadas"
    if not caminho_registro.exists():
        return {"versao": 1, "url": url, "tarefas": {}}
    try:
        with open(caminho_registro, "r", encoding="utf-8") as arquivo:
            registro = json.load(arquivo)
    except (OSError, json.JSONDecodeError) as erro:
        raise ErroAutomacao(
            etapa,
            f"Não foi possível ler o arquivo {caminho_registro}.\n"
            f"Detalhe: {erro}\n"
            "Corrija ou renomeie esse arquivo. ATENÇÃO: se ele for apagado, as "
            "tarefas da lista poderão ser enviadas novamente ao formulário."
        ) from erro
    if not isinstance(registro, dict) or not isinstance(registro.get("tarefas"), dict):
        raise ErroAutomacao(
            etapa,
            f"O arquivo {caminho_registro} está em formato inesperado.\n"
            "Corrija ou renomeie esse arquivo antes de continuar."
        )
    return registro




def salvar_registro(caminho_registro, registro):
    """Grava o registro de forma segura (arquivo temporário + substituição)."""
    etapa = "Gravar o registro de tarefas enviadas"
    temporario = caminho_registro.with_name(caminho_registro.name + ".tmp")
    try:
        with open(temporario, "w", encoding="utf-8") as arquivo:
            json.dump(registro, arquivo, ensure_ascii=False, indent=2)
        os.replace(temporario, caminho_registro)
    except OSError as erro:
        raise ErroAutomacao(
            etapa,
            f"A resposta FOI enviada ao formulário, mas NÃO foi possível gravar {caminho_registro}.\n"
            f"Detalhe: {erro}\n"
            "Se você executar o programa de novo, essa tarefa da lista pode ser enviada "
            "outra vez. Resolva o problema de gravação nessa pasta antes de continuar."
        ) from erro




def registrar_envio(ctx, id_tarefa, dados, origem):
    """Marca a tarefa como enviada (ou acrescenta um novo envio a uma tarefa existente)."""
    agora = datetime.now().isoformat(timespec="seconds")
    entrada = ctx.registro["tarefas"].get(id_tarefa)
    if entrada is None:
        entrada = {"origem": origem, "cadastrada_em": agora, "dados": dict(dados), "envios": []}
        ctx.registro["tarefas"][id_tarefa] = entrada
    entrada["dados"] = dict(dados)
    entrada["envios"].append({"quando": agora, "realizacoes": dados["realizacoes"]})
    salvar_registro(ctx.caminho_registro, ctx.registro)




def gerar_id_da_lista(item, contagem_conteudos):
    """
    ID estável para um item da lista:
    - se o item tiver "id", usa esse valor;
    - senão, usa um hash do conteúdo + número de ocorrência do mesmo conteúdo
      (assim duas tarefas idênticas continuam podendo existir).
    """
    if isinstance(item, dict) and str(item.get("id") or "").strip():
        return str(item["id"]).strip()
    base = {campo: (item.get(campo) if isinstance(item, dict) else None) for campo in CAMPOS}
    texto = json.dumps(base, sort_keys=True, ensure_ascii=False, default=str)
    resumo = hashlib.sha1(texto.encode("utf-8")).hexdigest()[:12]
    contagem_conteudos[resumo] = contagem_conteudos.get(resumo, 0) + 1
    return f"auto-{resumo}-{contagem_conteudos[resumo]}"




def preparar_lista_inicial():
    pendentes = []
    invalidas = 0
    contagem_conteudos = {}


    for posicao, item in enumerate(TAREFAS_PARA_CADASTRAR, start=1):
        id_tarefa = gerar_id_da_lista(item, contagem_conteudos)
        rotulo = f"Item {posicao} da lista"


        dados, erros = validar_dados_tarefa(item)
        if erros:
            invalidas += 1
            print(f"[ERRO] {rotulo} não será enviado por informações inválidas:")
            for erro in erros:
                print(f"       - {erro}")
            continue


        pendentes.append((id_tarefa, dados))


    return pendentes, invalidas




def consultar_tarefas(ctx):
    """Lista as tarefas registradas localmente: [(id, entrada), ...]."""
    return list(ctx.registro["tarefas"].items())






def verificar_ambiente():
    """Confere se o Playwright está instalado."""
    if sync_playwright is None:
        raise ErroAutomacao(
            "Verificar o ambiente",
            "A biblioteca playwright não está instalada.\n"
            "Instale com:  python -m pip install -r requirements_forms.txt"
        )




def validar_configuracoes():
    """Confere os valores configurados no início do arquivo."""
    etapa = "Validar as configurações"
    tempos = (
        ("TEMPO_ENTRE_CELULAS", TEMPO_ENTRE_CELULAS),
        ("TEMPO_ENTRE_TAREFAS", TEMPO_ENTRE_TAREFAS),
        ("TEMPO_FINAL", TEMPO_FINAL),
        ("TIMEOUT_SEGUNDOS", TIMEOUT_SEGUNDOS),
    )
    for nome, valor in tempos:
        if isinstance(valor, bool) or not isinstance(valor, (int, float)) or valor < 0:
            raise ErroAutomacao(etapa, f"{nome} deve ser um número maior ou igual a zero.")
    if not isinstance(MANTER_GOOGLEFORMS_ABERTO, bool):
        raise ErroAutomacao(etapa, "MANTER_GOOGLEFORMS_ABERTO deve ser True ou False.")
    if not isinstance(TAREFAS_PARA_CADASTRAR, list):
        raise ErroAutomacao(etapa, "TAREFAS_PARA_CADASTRAR deve ser uma lista [ ... ].")
    for campo in CAMPOS:
        if not str(PERGUNTAS_DO_FORMULARIO.get(campo, "")).strip():
            raise ErroAutomacao(etapa, f"PERGUNTAS_DO_FORMULARIO['{campo}'] está vazio.")




def validar_url_forms(url_texto):
    """Verifica se URL_FORMS é um link válido do Google Forms. Nunca cria formulários."""
    etapa = "Validar o link do formulário"
    url = str(url_texto).strip().strip('"')
    if not url or "COLE_AQUI" in url:
        raise ErroAutomacao(etapa, "Substitua URL_FORMS, no início do arquivo, pelo link do seu formulário.")
    if not url.lower().startswith("https://"):
        raise ErroAutomacao(
            etapa,
            "URL_FORMS precisa ser o LINK do Google Forms (começa com https://),\n"
            "e não um caminho de arquivo do computador."
        )
    partes = urlparse(url)
    host = (partes.hostname or "").lower()
    eh_forms = (host in ("docs.google.com", "forms.google.com") and "/forms" in partes.path) \
        or host == "forms.gle"
    if not eh_forms:
        raise ErroAutomacao(
            etapa,
            f"O link não parece ser de um Google Forms: {url}\n"
            "Exemplo válido: https://docs.google.com/forms/d/e/.../viewform"
        )
    return url




def iniciar_forms(ctx):
    """Abre o navegador de forma VISÍVEL e maximizada, com cursor vermelho visível."""
    etapa = "Iniciar o navegador"
    try:
        ctx.playwright = sync_playwright().start()
    except Exception as erro:
        raise ErroAutomacao(etapa, f"Não foi possível iniciar o Playwright: {erro}") from erro


    canais = [NAVEGADOR_CANAL]
    if NAVEGADOR_CANAL:
        canais.append(None)
    ultimo_erro = None
    for canal in canais:
        try:
            ctx.navegador = ctx.playwright.chromium.launch(
                channel=canal, headless=False, args=["--start-maximized"]
            )
            if canal != NAVEGADOR_CANAL:
                print("[AVISO] Navegador configurado indisponível; usando o Chromium do Playwright.")
            break
        except PlaywrightError as erro:
            ultimo_erro = erro
            print(f"[AVISO] Não foi possível abrir o navegador '{canal or 'chromium'}'.")
    if ctx.navegador is None:
        raise ErroAutomacao(
            etapa,
            "Não foi possível abrir nenhum navegador.\n"
            "Opção 1: instale o Chromium do Playwright com:  python -m playwright install chromium\n"
            "         e use NAVEGADOR_CANAL = None.\n"
            "Opção 2: instale o Microsoft Edge ou o Google Chrome e ajuste NAVEGADOR_CANAL.\n"
            f"Detalhe: {ultimo_erro}"
        )


    try:
        ctx.contexto_navegador = ctx.navegador.new_context(no_viewport=True, locale="pt-BR")
        ctx.contexto_navegador.add_init_script(JS_CURSOR_VISIVEL)
        ctx.pagina = ctx.contexto_navegador.new_page()
        ctx.pagina.set_default_timeout(TIMEOUT_SEGUNDOS * 1000)
    except PlaywrightError as erro:
        raise ErroAutomacao(etapa, f"Falha ao preparar a janela do navegador: {erro}") from erro




def abrir_formulario(ctx):
    """Abre (ou recarrega) o formulário vazio e espera as perguntas aparecerem."""
    etapa = "Abrir o formulário"
    try:
        ctx.pagina.goto(ctx.url, wait_until="domcontentloaded")
    except PlaywrightError as erro:
        raise ErroAutomacao(
            etapa,
            "Não foi possível abrir o link. Verifique sua internet e se o link está correto.\n"
            f"Detalhe: {erro}"
        ) from erro


    if "accounts.google.com" in ctx.pagina.url:
        raise ErroAutomacao(
            etapa,
            "Este formulário exige LOGIN no Google, e este programa não faz login.\n"
            "No Google Forms, em Configurações > Respostas, desative a restrição de "
            "'Limitar a 1 resposta' e a restrição a usuários da organização."
        )


    try:
        ctx.pagina.wait_for_selector('div[role="listitem"]', state="visible")
    except PlaywrightError as erro:
        try:
            texto_pagina = ctx.pagina.inner_text("body")
        except PlaywrightError:
            texto_pagina = ""
        if re.search(r"n[ãa]o est[áa] mais aceitando|no longer accepting", texto_pagina, re.I):
            raise ErroAutomacao(etapa, "O formulário não está mais aceitando respostas.") from erro
        raise ErroAutomacao(
            etapa,
            "O formulário não carregou as perguntas. Confira se o link está correto e se o "
            f"formulário está publicado.\nDetalhe: {erro}"
        ) from erro




def fechar_navegador(ctx):
    """Fecha o navegador e o Playwright (seguro para chamar mais de uma vez)."""
    if ctx is None:
        return
    try:
        if ctx.navegador is not None:
            ctx.navegador.close()
    except PlaywrightError as erro:
        print(f"[AVISO] Não foi possível fechar o navegador: {erro}")
    ctx.navegador = None
    try:
        if ctx.playwright is not None:
            ctx.playwright.stop()
    except PlaywrightError as erro:
        print(f"[AVISO] Não foi possível encerrar o Playwright: {erro}")
    ctx.playwright = None






def extrair_titulo(item):
    """Texto do título da pergunta (primeira linha do cabeçalho, sem o asterisco)."""
    cabecalho = item.locator('[role="heading"]')
    if cabecalho.count() == 0:
        return ""
    texto = cabecalho.first.inner_text().strip()
    if not texto:
        return ""
    return texto.splitlines()[0].replace("*", "").strip()




def listar_perguntas(ctx):
    """Retorna [(elemento, titulo)] das perguntas visíveis na página atual."""
    itens = ctx.pagina.locator('div[role="listitem"]')
    resultado = []
    for indice in range(itens.count()):
        item = itens.nth(indice)
        if not item.is_visible():
            continue
        titulo = extrair_titulo(item)
        if titulo:
            resultado.append((item, titulo))
    return resultado




def localizar_pergunta(perguntas, titulo_procurado):
    """Acha a pergunta pelo título (exato; senão, parcial). None se não estiver na página."""
    etapa = "Localizar pergunta no formulário"
    alvo = sem_acento(titulo_procurado)
    exatos = [(i, t) for i, t in perguntas if sem_acento(t) == alvo]
    if len(exatos) == 1:
        return exatos[0][0]
    if len(exatos) > 1:
        raise ErroAutomacao(etapa, f"Há mais de uma pergunta com o título '{titulo_procurado}'.")
    parciais = [(i, t) for i, t in perguntas if alvo in sem_acento(t)]
    if len(parciais) == 1:
        return parciais[0][0]
    if len(parciais) > 1:
        titulos = ", ".join(f"'{t}'" for _, t in parciais)
        raise ErroAutomacao(
            etapa,
            f"O título '{titulo_procurado}' corresponde a mais de uma pergunta: {titulos}.\n"
            "Ajuste PERGUNTAS_DO_FORMULARIO com o título exato."
        )
    return None




def encontrar_proxima_pergunta(ctx, pendentes):
    """Primeira pergunta pendente (na sequência definida) que está na página atual."""
    perguntas = listar_perguntas(ctx)
    for campo in pendentes:
        item = localizar_pergunta(perguntas, PERGUNTAS_DO_FORMULARIO[campo])
        if item is not None:
            return campo, item
    return None, None




def mover_mouse_ate(ctx, elemento):
    """Move o cursor (visível) até o centro do elemento. Retorna (x, y)."""
    elemento.scroll_into_view_if_needed()
    caixa = elemento.bounding_box()
    if caixa is None:
        raise ErroAutomacao("Mover o mouse", "O elemento não está visível na tela.")
    x = caixa["x"] + caixa["width"] / 2
    y = caixa["y"] + caixa["height"] / 2
    ctx.pagina.mouse.move(x, y, steps=PASSOS_MOVIMENTO_MOUSE)
    return x, y




def clicar_elemento(ctx, elemento):
    """Move o cursor até o elemento e clica nele."""
    x, y = mover_mouse_ate(ctx, elemento)
    time.sleep(0.15)
    ctx.pagina.mouse.click(x, y)




def casar_opcao(valor, rotulos):
    """Índice da opção cujo rótulo corresponde ao valor (exato; senão, começa com o valor)."""
    alvo = sem_acento(valor)
    for indice, rotulo in enumerate(rotulos):
        if sem_acento(rotulo) == alvo:
            return indice
    candidatos = []
    for indice, rotulo in enumerate(rotulos):
        normal = sem_acento(rotulo)
        if normal.startswith(alvo) and len(normal) > len(alvo) and not normal[len(alvo)].isalnum():
            candidatos.append(indice)
    if len(candidatos) == 1:
        return candidatos[0]
    return None




def rotulo_da_opcao(elemento):
    """Texto de uma opção (data-value, aria-label ou texto visível)."""
    for atributo in ("data-value", "aria-label"):
        valor = elemento.get_attribute(atributo)
        if valor:
            return valor.strip()
    return elemento.inner_text().strip()




def erro_opcao_inexistente(campo, valor, rotulos):
    return ErroAutomacao(
        f"Preencher a pergunta '{PERGUNTAS_DO_FORMULARIO[campo]}'",
        f"A opção '{valor}' não existe nesta pergunta.\n"
        "Opções encontradas no formulário: " + ", ".join(f"'{r}'" for r in rotulos) + "\n"
        "Ajuste o valor na lista de tarefas para ficar igual a uma das opções."
    )




def selecionar_opcao_marcavel(ctx, campo, item, valor, opcoes):
    """Clica em uma opção de múltipla escolha, caixa de seleção ou escala."""
    elementos = [opcoes.nth(i) for i in range(opcoes.count())]
    rotulos = [rotulo_da_opcao(e) for e in elementos]
    indice = casar_opcao(valor, rotulos)
    if indice is None:
        raise erro_opcao_inexistente(campo, valor, rotulos)
    alvo = elementos[indice]
    clicar_elemento(ctx, alvo)
    time.sleep(0.3)
    if alvo.get_attribute("aria-checked") != "true":
        raise ErroAutomacao(
            f"Preencher a pergunta '{PERGUNTAS_DO_FORMULARIO[campo]}'",
            f"Cliquei na opção '{rotulos[indice]}', mas ela não ficou marcada."
        )




def selecionar_escala_urgencia(ctx, item, valor):
    """Seleciona a posição de 1 a 5 na escala de urgência."""
    etapa = f"Preencher a pergunta '{PERGUNTAS_DO_FORMULARIO['urgencia']}'"
    numero, erro = converter_urgencia(valor)
    if erro:
        raise ErroAutomacao(etapa, erro)


    opcoes = item.locator('[role="radio"]')
    if opcoes.count() != 5:
        raise ErroAutomacao(
            etapa,
            f"Esperava uma escala com 5 opções (1 a 5), mas encontrei {opcoes.count()}."
        )
    alvo = opcoes.nth(numero - 1)
    clicar_elemento(ctx, alvo)
    time.sleep(0.3)
    if alvo.get_attribute("aria-checked") != "true":
        raise ErroAutomacao(etapa, f"A opção {numero} da escala não ficou marcada.")




def selecionar_opcao_lista_suspensa(ctx, campo, caixa, valor):
    """Abre uma lista suspensa e escolhe a opção."""
    clicar_elemento(ctx, caixa.first)
    time.sleep(0.5)
    opcoes = ctx.pagina.locator('[role="option"]:visible')
    elementos = []
    for i in range(opcoes.count()):
        elemento = opcoes.nth(i)
        if rotulo_da_opcao(elemento):
            elementos.append(elemento)
    rotulos = [rotulo_da_opcao(e) for e in elementos]
    indice = casar_opcao(valor, rotulos)
    if indice is None:
        raise erro_opcao_inexistente(campo, valor, rotulos)
    clicar_elemento(ctx, elementos[indice])




def digitar_texto(ctx, campo, item, valor):
    """Clica no campo de texto e digita o valor letra por letra."""
    etapa = f"Preencher a pergunta '{PERGUNTAS_DO_FORMULARIO[campo]}'"
    seletor = ('textarea, input[type="text"], input[type="number"], '
               'input[type="email"], input:not([type])')
    campos_texto = item.locator(seletor)
    if campos_texto.count() == 0:
        raise ErroAutomacao(etapa, "Não encontrei opções nem campo de texto nesta pergunta (tipo não suportado).")
    caixa = campos_texto.first
    clicar_elemento(ctx, caixa)
    ctx.pagina.keyboard.type(str(valor), delay=ATRASO_DIGITACAO_MS)
    time.sleep(0.2)
    if caixa.input_value() != str(valor):
        raise ErroAutomacao(etapa, "O texto digitado não corresponde ao esperado no campo.")




def preencher_pergunta(ctx, campo, item, valor):
    """Preenche uma pergunta, detectando o tipo (opções, lista suspensa ou texto)."""
    etapa = f"Preencher a pergunta '{PERGUNTAS_DO_FORMULARIO[campo]}'"
    try:
        if campo == "urgencia":
            selecionar_escala_urgencia(ctx, item, valor)
            return
        opcoes = item.locator('[role="radio"], [role="checkbox"]')
        if opcoes.count() > 0:
            selecionar_opcao_marcavel(ctx, campo, item, valor, opcoes)
            return
        lista_suspensa = item.locator('[role="listbox"]')
        if lista_suspensa.count() > 0:
            selecionar_opcao_lista_suspensa(ctx, campo, lista_suspensa, valor)
            return
        digitar_texto(ctx, campo, item, valor)
    except PlaywrightError as erro:
        raise ErroAutomacao(etapa, f"O navegador não conseguiu preencher a pergunta.\nDetalhe: {erro}") from erro




def clicar_botao(ctx, padrao_nome):
    """Clica em um botão pelo nome (regex). Retorna False se o botão não existir."""
    botoes = ctx.pagina.get_by_role("button", name=re.compile(padrao_nome, re.I))
    if botoes.count() == 0:
        return False
    clicar_elemento(ctx, botoes.first)
    return True




def coletar_alertas(ctx):
    """Textos de avisos de validação visíveis (ex.: pergunta obrigatória)."""
    textos = []
    alertas = ctx.pagina.locator('[role="alert"]')
    for i in range(alertas.count()):
        alerta = alertas.nth(i)
        if alerta.is_visible():
            texto = alerta.inner_text().strip()
            if texto:
                textos.append(texto)
    return textos




def salvar_alteracoes(ctx):
    """'Salvar' no Google Forms = clicar em Enviar e esperar a confirmação."""
    etapa = "Enviar o formulário (salvar)"
    print("Enviando formulário...")
    try:
        if not clicar_botao(ctx, r"^\s*(Enviar|Submit)\s*$"):
            raise ErroAutomacao(etapa, "Não encontrei o botão 'Enviar' na página.")
        try:
            ctx.pagina.wait_for_url(re.compile(r"formResponse"))
        except PlaywrightError as erro:
            alertas = coletar_alertas(ctx)
            detalhe = "\n".join(alertas) if alertas else "Nenhuma confirmação foi detectada."
            raise ErroAutomacao(
                etapa,
                "A confirmação de envio não apareceu.\n"
                f"Avisos do formulário: {detalhe}\n"
                "Verifique nas respostas do formulário se esta resposta foi registrada antes de tentar de novo."
            ) from erro
    except PlaywrightError as erro:
        raise ErroAutomacao(etapa, f"Falha ao enviar: {erro}") from erro




def preencher_formulario(ctx, dados):
    """Preenche todas as perguntas na sequência, passando de página se necessário, e envia."""
    etapa = "Preencher o formulário"
    pendentes = list(SEQUENCIA_PREENCHIMENTO)
    try:
        for _pagina in range(10):
            while True:
                campo, item = encontrar_proxima_pergunta(ctx, pendentes)
                if campo is None:
                    break
                print(f"Preenchendo '{PERGUNTAS_DO_FORMULARIO[campo]}'...")
                preencher_pergunta(ctx, campo, item, dados[campo])
                pendentes.remove(campo)
                time.sleep(TEMPO_ENTRE_CELULAS)
            if not pendentes:
                break
            if not clicar_botao(ctx, r"^\s*(Próxima|Proxima|Next)\s*$"):
                break
            time.sleep(0.8)
    except PlaywrightError as erro:
        raise ErroAutomacao(etapa, f"Falha ao interagir com a página: {erro}") from erro


    if pendentes:
        titulos = ", ".join(f"'{PERGUNTAS_DO_FORMULARIO[c]}'" for c in pendentes)
        raise ErroAutomacao(
            etapa,
            f"Não encontrei no formulário as perguntas: {titulos}.\n"
            "Ajuste PERGUNTAS_DO_FORMULARIO com os títulos exatos do seu formulário."
        )
    salvar_alteracoes(ctx)






def cadastrar_tarefa(ctx, dados, id_tarefa, origem):
    """Abre um formulário vazio, preenche, envia e registra o envio localmente."""
    abrir_formulario(ctx)
    preencher_formulario(ctx, dados)
    registrar_envio(ctx, id_tarefa, dados, origem)
    print("[OK] Tarefa cadastrada!")




def processar_lista_inicial(ctx):
    """Cadastra automaticamente todas as tarefas válidas da lista."""
    pendentes, invalidas = preparar_lista_inicial()
    print("")
    if invalidas:
        print(f"[AVISO] {invalidas} item(ns) da lista foram ignorados por erro (veja acima).")
    if not pendentes:
        print("[INFO] Nenhuma tarefa válida para cadastrar.")
        return


    total = len(pendentes)
    for numero, (id_tarefa, dados) in enumerate(pendentes, start=1):
        print("")
        print(f"[CADASTRO] Tarefa {numero} de {total}")
        try:
            cadastrar_tarefa(ctx, dados, id_tarefa, origem="lista")
        except ErroAutomacao as erro:
            exibir_erro(erro)
            print(f"[AVISO] O cadastro automático foi interrompido. Tarefas não processadas: {total - numero + 1}.")
            print("        Corrija o problema e execute novamente para enviar a lista novamente.")
            return
        time.sleep(TEMPO_ENTRE_TAREFAS)
    print("")
    print("[OK] Cadastro automático concluído.")






def pedir_texto(mensagem):
    """Pede um texto (Enter vazio = None)."""
    entrada = input(mensagem).strip()
    return entrada if entrada else None




def pedir_realizacoes(padrao=None):
    """Pede um valor de realizações que exista entre as opções do formulário."""
    opcoes = ", ".join(str(o) for o in OPCOES_REALIZACOES)
    complemento = f"Enter = {padrao}" if padrao is not None else "Enter cancela"
    while True:
        entrada = input(f"Realizadas quantas vezes ({opcoes}; {complemento}): ").strip()
        if entrada == "":
            return padrao
        numero, erro = converter_realizacoes(entrada)
        if erro:
            print(f"[ERRO] {erro}")
            continue
        return numero




def escolher_status(padrao=None):
    """Lista numerada de status. Enter vazio devolve o padrão (ou None = cancelar)."""
    print("")
    for numero, status in enumerate(STATUS_PERMITIDOS, start=1):
        print(f"  {numero} - {status}")
    complemento = f"Enter = {padrao}" if padrao else "Enter cancela"
    while True:
        entrada = input(f"Escolha o status ({complemento}): ").strip()
        if entrada == "":
            return padrao
        if entrada.isdigit() and 1 <= int(entrada) <= len(STATUS_PERMITIDOS):
            return STATUS_PERMITIDOS[int(entrada) - 1]
        status = normalizar_status(entrada)
        if status:
            return status
        print("[ERRO] Opção inválida.")




def pedir_ajuda(padrao=None):
    """Pergunta se houve ajuda externa (Sim/Não)."""
    complemento = f"Enter = {padrao}" if padrao else "Enter cancela"
    while True:
        entrada = input(f"Ajuda externa? (S = Sim / N = Não, {complemento}): ").strip()
        if entrada == "":
            return padrao
        valor = normalizar_ajuda(entrada)
        if valor:
            return valor
        print("[ERRO] Responda S ou N.")




def pedir_urgencia(padrao=None):
    """Pede a urgência de 1 a 5."""
    complemento = f"Enter = {padrao}" if padrao else "Enter cancela"
    while True:
        entrada = input(f"Urgência de 1 a 5 ({complemento}): ").strip()
        if entrada == "":
            return padrao
        numero, erro = converter_urgencia(entrada)
        if erro:
            print(f"[ERRO] {erro}")
            continue
        return numero




def pedir_confirmacao(mensagem):
    """Pergunta sim/não (padrão: não)."""
    return input(mensagem + " (s/N): ").strip().lower() in ("s", "sim")




def exibir_tarefas(tarefas):
    """Mostra as tarefas registradas, numeradas, em formato de tabela."""
    def cortar(texto, largura):
        texto = str(texto).replace("\n", " ")
        return texto if len(texto) <= largura else texto[:largura - 1] + "…"


    larguras = (4, 26, 12, 20, 6, 20, 6, 5, 19)
    cabecalho = ("Nº", "Tarefa", "Tempo", "Descrição", "Real.", "Status", "Ajuda", "Urg.", "Último envio")
    separador = "-" * (sum(larguras) + len(larguras) - 1)
    print("")
    print(" ".join(t.ljust(l) for t, l in zip(cabecalho, larguras)))
    print(separador)
    for numero, (_id, entrada) in enumerate(tarefas, start=1):
        d = entrada["dados"]
        ultimo = entrada["envios"][-1]["quando"].replace("T", " ") if entrada["envios"] else ""
        colunas = [numero, d["tarefa"], d["tempo_medio"], d["descricao"], d["realizacoes"],
                   d["status"], d["ajuda_externa"], d["urgencia"], ultimo]
        print(" ".join(cortar(v, l).ljust(l) for v, l in zip(colunas, larguras)))
    print(separador)
    print(f"Total: {len(tarefas)} tarefa(s)")




def escolher_tarefa(ctx):
    """Lista numerada das tarefas registradas; devolve (id, entrada) ou None."""
    tarefas = consultar_tarefas(ctx)
    if not tarefas:
        print("[AVISO] Nenhuma tarefa foi cadastrada por este programa ainda.")
        return None
    exibir_tarefas(tarefas)
    while True:
        entrada = input("Escolha pelo Nº da lista (Enter cancela): ").strip()
        if entrada == "":
            return None
        if entrada.isdigit() and 1 <= int(entrada) <= len(tarefas):
            return tarefas[int(entrada) - 1]
        print("[ERRO] Opção inválida.")






def cadastrar_nova_tarefa(ctx):
    """Opção 1: pergunta os dados no terminal e preenche o formulário visualmente."""
    print("")
    print("--- Cadastrar nova tarefa (Enter vazio no nome cancela) ---")
    nome = pedir_texto("Nome da tarefa: ")
    if nome is None:
        print("[CANCELADO] Nenhuma tarefa foi cadastrada.")
        return


    descricao = pedir_texto("Tipo/descrição: ")
    realizacoes = pedir_realizacoes(padrao=1)
    status = escolher_status(padrao="Não iniciada")
    ajuda = pedir_ajuda(padrao="Não")
    tempo = pedir_texto("Tempo médio (ex.: 2 horas): ")
    urgencia = pedir_urgencia(padrao=1)


    dados, erros = validar_dados_tarefa({
        "tarefa": nome, "tempo_medio": tempo, "descricao": descricao,
        "realizacoes": realizacoes, "status": status,
        "ajuda_externa": ajuda, "urgencia": urgencia
    })
    if erros:
        print("[ERRO] Informações inválidas:")
        for erro in erros:
            print(f"       - {erro}")
        return


    print("")
    print("[CADASTRO] Nova tarefa")
    cadastrar_tarefa(ctx, dados, "menu-" + uuid.uuid4().hex[:12], origem="menu")




def visualizar_tarefas(ctx):
    """Opção 2: mostra as tarefas que este programa já enviou (registro local)."""
    tarefas = consultar_tarefas(ctx)
    if not tarefas:
        print("[AVISO] Nenhuma tarefa foi cadastrada por este programa ainda.")
        return
    exibir_tarefas(tarefas)
    print("(Lista do registro local: o Google Forms não permite consultar respostas sem login.)")




def registrar_nova_realizacao(ctx):
    """Opção 3: envia uma NOVA resposta com a quantidade de realizações atualizada."""
    escolhida = escolher_tarefa(ctx)
    if escolhida is None:
        print("[CANCELADO] Nada foi enviado.")
        return
    id_tarefa, entrada = escolhida
    dados = dict(entrada["dados"])
    atual = dados["realizacoes"]
    print(f"Quantidade atual de realizações: {atual}")


    sugestao = atual + 1 if (atual + 1) in OPCOES_REALIZACOES else None
    novo = pedir_realizacoes(padrao=sugestao)
    if novo is None:
        print("[CANCELADO] Nada foi enviado.")
        return


    print("[AVISO] Isto envia uma NOVA resposta ao Google Forms com os mesmos dados da tarefa.")
    print("        A resposta anterior não é editada nem apagada.")
    if not pedir_confirmacao("Confirmar envio?"):
        print("[CANCELADO] Nada foi enviado.")
        return


    dados["realizacoes"] = novo
    print("")
    print("[CADASTRO] Nova realização")
    abrir_formulario(ctx)
    preencher_formulario(ctx, dados)
    registrar_envio(ctx, id_tarefa, dados, origem=entrada["origem"])
    print(f"[OK] Realizações atualizadas de {atual} para {novo}.")






def exibir_menu():
    """Mostra o menu principal."""
    print("")
    print("==========================================")
    print("     AUTOMAÇÃO DE TAREFAS — GOOGLE FORMS")
    print("==========================================")
    print("")
    print("1 - Cadastrar nova tarefa")
    print("2 - Visualizar tarefas cadastradas")
    print("3 - Salvar e finalizar")
    print("")
    print("==========================================")




def executar_acao(ctx, descricao, funcao):
    """Executa uma opção do menu sem derrubar o programa em caso de erro."""
    try:
        funcao(ctx)
    except ErroAutomacao as erro:
        exibir_erro(erro)
    except KeyboardInterrupt:
        print("\n[CANCELADO] Operação interrompida pelo usuário.")
    except Exception as erro:
        print(f"\n[ERRO] Erro inesperado na etapa '{descricao}': {erro}")
        traceback.print_exc()




def executar_menu(ctx):
    """Repete o menu até o usuário escolher a opção 3."""
    acoes = {
        "1": ("Cadastrar nova tarefa", cadastrar_nova_tarefa),
        "2": ("Visualizar tarefas cadastradas", visualizar_tarefas),
    }
    while True:
        exibir_menu()
        try:
            opcao = input("Escolha uma opção: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n[INFO] Entrada encerrada. Finalizando...")
            return
        if opcao == "3":
            return
        if opcao in acoes:
            descricao, funcao = acoes[opcao]
            executar_acao(ctx, descricao, funcao)
        else:
            print("[ERRO] Opção inválida. Digite 1, 2 ou 3.")




def finalizar_programa(ctx):
    """Encerra o programa. As respostas já foram enviadas durante a execução."""
    print("")
    print("[FINALIZANDO] Encerrando...")
    print("[OK] Todas as respostas foram enviadas ao Google Forms durante a execução.")
    time.sleep(TEMPO_FINAL)
    if MANTER_GOOGLEFORMS_ABERTO:
        print("[OK] O navegador foi mantido aberto.")
        try:
            input("Pressione Enter para encerrar o programa (isso também fecha o navegador)... ")
        except (EOFError, KeyboardInterrupt):
            print("")
    fechar_navegador(ctx)
    print("[CONCLUÍDO] Programa finalizado.")






def main():
    print("[INICIANDO] Automação de tarefas...")
    print("")
    ctx = None
    try:
        verificar_ambiente()
        validar_configuracoes()
        url = validar_url_forms(URL_FORMS)
        print("[OK] Link do Google Forms válido.")


        caminho_registro = definir_caminho_registro(url)
        registro = carregar_registro(caminho_registro, url)


        ctx = Contexto(url, caminho_registro, registro)
        iniciar_forms(ctx)
        print("[OK] Navegador iniciado.")
        abrir_formulario(ctx)
        print("[OK] Formulário aberto.")


        processar_lista_inicial(ctx)
        executar_menu(ctx)
        finalizar_programa(ctx)
    except ErroAutomacao as erro:
        exibir_erro(erro)
        sys.exit(1)
    except KeyboardInterrupt:
        print("\n[INTERROMPIDO] Execução interrompida pelo usuário.")
        sys.exit(130)
    except Exception as erro:
        print(f"\n[ERRO] Erro inesperado: {erro}")
        traceback.print_exc()
        print("       As respostas já enviadas e registradas foram preservadas.")
        sys.exit(1)
    finally:
        fechar_navegador(ctx)




if __name__ == "__main__":
    main()