import streamlit as st
import pandas as pd
from datetime import datetime, timedelta
import random
import re
import hashlib
import asyncio
import libsql_client

# --- CONFIGURAÇÃO DA PÁGINA (RESPONSIVA CELULAR E PC) ---
st.set_page_config(page_title="PDV Pro", page_icon="🛒", layout="wide")

# --- CSS PARA CARDS DE VALOR E NAVEGAÇÃO EMBAIXO (MOBILE-FRIENDLY) ---
st.markdown("""
<style>
[data-testid="stSidebar"], [data-testid="stSidebarNav"] {
    display: none !important;
}
[data-testid="stMetricValue"] {
    font-size: clamp(1.15rem, 2.2vw, 1.65rem) !important;
    white-space: normal !important;
    overflow-wrap: break-word !important;
    text-overflow: unset !important;
}
[data-testid="stMetricLabel"] {
    font-size: 0.9rem !important;
}
.card-valor {
    background-color: rgba(255, 255, 255, 0.05);
    border: 1px solid rgba(255, 255, 255, 0.12);
    border-radius: 8px;
    padding: 10px 12px;
    margin-bottom: 8px;
}
.card-valor-titulo {
    font-size: 0.82rem;
    opacity: 0.8;
    margin-bottom: 2px;
}
.card-valor-num {
    font-size: 1.25rem;
    font-weight: 700;
    word-break: break-word;
}
.barra-inferior-label {
    font-size: 0.85rem;
    font-weight: 600;
    opacity: 0.85;
    margin-top: 16px;
    margin-bottom: 6px;
}
</style>
""", unsafe_allow_html=True)

def render_card_valor(container, titulo, valor_str, cor="#FFFFFF"):
    container.markdown(
        f"""
        <div class="card-valor">
            <div class="card-valor-titulo">{titulo}</div>
            <div class="card-valor-num" style="color: {cor};">{valor_str}</div>
        </div>
        """,
        unsafe_allow_html=True
    )

def sanitizar_loja(texto):
    limpo = re.sub(r"[^a-zA-Z0-9_-]", "_", texto.strip().lower())
    return re.sub(r"_+", "_", limpo).strip("_")

def hash_senha(senha):
    return hashlib.sha256(senha.encode("utf-8")).hexdigest()

# --- CAMADA DE CONEXÃO COM TURSO (LIBSQL) ---
def _url_turso_https():
    url = st.secrets["TURSO_DATABASE_URL"].strip()
    if url.startswith("libsql://"):
        return "https://" + url[len("libsql://"):]
    return url

def _rodar_async(coro):
    try:
        loop = asyncio.get_event_loop()
        if loop.is_closed():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    return loop.run_until_complete(coro)

class TursoCursor:
    def __init__(self, conn_turso, loja_id=None):
        self._conn = conn_turso
        self._loja_id = loja_id
        self._rows = []
        self._cols = []
        self.lastrowid = None

    def _preparar_sql(self, sql, params=()):
        s = sql.strip()
        p = list(params) if params else []
        if self._loja_id:
            if re.match(r"^SELECT\s+\*\s+FROM\s+([a-zA-Z0-9_]+)(.*)$", s, re.IGNORECASE | re.DOTALL):
                m = re.match(r"^SELECT\s+\*\s+FROM\s+([a-zA-Z0-9_]+)(.*)$", s, re.IGNORECASE | re.DOTALL)
                tbl, rest = m.group(1), m.group(2)
                if tbl != "config_loja":
                    if re.search(r"\bWHERE\b", rest, re.IGNORECASE):
                        rest = re.sub(r"\bWHERE\b", f"WHERE loja_id = ? AND (", rest, count=1, flags=re.IGNORECASE)
                        if re.search(r"\bORDER\s+BY\b", rest, re.IGNORECASE):
                            rest = re.sub(r"\bORDER\s+BY\b", ") ORDER BY", rest, count=1, flags=re.IGNORECASE)
                        else:
                            rest = rest + ")"
                    else:
                        if re.search(r"\bORDER\s+BY\b", rest, re.IGNORECASE):
                            rest = re.sub(r"\bORDER\s+BY\b", "WHERE loja_id = ? ORDER BY", rest, count=1, flags=re.IGNORECASE)
                        else:
                            rest = f"{rest} WHERE loja_id = ?"
                    p = [self._loja_id] + p
                    s = f"SELECT * FROM {tbl}{rest}"
            elif re.match(r"^SELECT\s+(.*?)\s+FROM\s+([a-zA-Z0-9_]+)(.*)$", s, re.IGNORECASE | re.DOTALL):
                m = re.match(r"^SELECT\s+(.*?)\s+FROM\s+([a-zA-Z0-9_]+)(.*)$", s, re.IGNORECASE | re.DOTALL)
                cols_txt, tbl, rest = m.group(1), m.group(2), m.group(3)
                if tbl != "config_loja":
                    if re.search(r"\bWHERE\b", rest, re.IGNORECASE):
                        rest = re.sub(r"\bWHERE\b", "WHERE loja_id = ? AND (", rest, count=1, flags=re.IGNORECASE)
                        if re.search(r"\bORDER\s+BY\b", rest, re.IGNORECASE):
                            rest = re.sub(r"\bORDER\s+BY\b", ") ORDER BY", rest, count=1, flags=re.IGNORECASE)
                        else:
                            rest = rest + ")"
                    else:
                        if re.search(r"\bORDER\s+BY\b", rest, re.IGNORECASE):
                            rest = re.sub(r"\bORDER\s+BY\b", "WHERE loja_id = ? ORDER BY", rest, count=1, flags=re.IGNORECASE)
                        else:
                            rest = f"{rest} WHERE loja_id = ?"
                    p = [self._loja_id] + p
                    s = f"SELECT {cols_txt} FROM {tbl}{rest}"
            elif re.match(r"^INSERT\s+(OR\s+IGNORE\s+)?INTO\s+([a-zA-Z0-9_]+)\s*\(([^)]+)\)\s*VALUES\s*\(([^)]+)\)", s, re.IGNORECASE | re.DOTALL):
                m = re.match(r"^INSERT\s+(OR\s+IGNORE\s+)?INTO\s+([a-zA-Z0-9_]+)\s*\(([^)]+)\)\s*VALUES\s*\(([^)]+)\)", s, re.IGNORECASE | re.DOTALL)
                or_ign, tbl, cols_str, vals_str = m.group(1) or "", m.group(2), m.group(3), m.group(4)
                if tbl != "config_loja" and "loja_id" not in [c_.strip().lower() for c_ in cols_str.split(",")]:
                    s = f"INSERT {or_ign}INTO {tbl} (loja_id, {cols_str}) VALUES (?, {vals_str})"
                    p = [self._loja_id] + p
            elif re.match(r"^UPDATE\s+([a-zA-Z0-9_]+)\s+SET\s+(.*)$", s, re.IGNORECASE | re.DOTALL):
                m = re.match(r"^UPDATE\s+([a-zA-Z0-9_]+)\s+SET\s+(.*)$", s, re.IGNORECASE | re.DOTALL)
                tbl, rest = m.group(1), m.group(2)
                if tbl != "config_loja":
                    if re.search(r"\bWHERE\b", rest, re.IGNORECASE):
                        rest = re.sub(r"\bWHERE\b", "WHERE loja_id = ? AND (", rest, count=1, flags=re.IGNORECASE) + ")"
                    else:
                        rest = f"{rest} WHERE loja_id = ?"
                    p = [self._loja_id] + p
                    s = f"UPDATE {tbl} SET {rest}"
            elif re.match(r"^DELETE\s+FROM\s+([a-zA-Z0-9_]+)(.*)$", s, re.IGNORECASE | re.DOTALL):
                m = re.match(r"^DELETE\s+FROM\s+([a-zA-Z0-9_]+)(.*)$", s, re.IGNORECASE | re.DOTALL)
                tbl, rest = m.group(1), m.group(2)
                if tbl != "config_loja":
                    if re.search(r"\bWHERE\b", rest, re.IGNORECASE):
                        rest = re.sub(r"\bWHERE\b", "WHERE loja_id = ? AND (", rest, count=1, flags=re.IGNORECASE) + ")"
                    else:
                        rest = f"{rest} WHERE loja_id = ?"
                    p = [self._loja_id] + p
                    s = f"DELETE FROM {tbl}{rest}"
        return s, p

    def execute(self, sql, params=()):
        s_clean = sql.strip()
        if s_clean.upper().startswith("PRAGMA TABLE_INFO("):
            m = re.match(r"^PRAGMA\s+TABLE_INFO\(([a-zA-Z0-9_]+)\)", s_clean, re.IGNORECASE)
            tbl = m.group(1) if m else ""
            async def _run_pragma():
                async with libsql_client.create_client(_url_turso_https(), auth_token=st.secrets["TURSO_AUTH_TOKEN"]) as client:
                    return await client.execute(f"PRAGMA table_info({tbl})")
            res = _rodar_async(_run_pragma())
            self._cols = [c_.name for c_ in res.columns]
            self._rows = [tuple(r_) for r_ in res.rows]
            return self

        s_prep, p_prep = self._preparar_sql(sql, params)
        async def _run_q():
            async with libsql_client.create_client(_url_turso_https(), auth_token=st.secrets["TURSO_AUTH_TOKEN"]) as client:
                return await client.execute(s_prep, p_prep)
        res = _rodar_async(_run_q())
        self._cols = [c_.name for c_ in res.columns]
        self._rows = [tuple(r_) for r_ in res.rows]
        self.lastrowid = res.last_insert_rowid
        return self

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)

class TursoConn:
    def __init__(self, loja_id=None):
        self._loja_id = loja_id

    def cursor(self):
        return TursoCursor(self, loja_id=self._loja_id)

    def commit(self):
        pass

    def close(self):
        pass

def ler_df_turso(sql, conn_obj, params=()):
    cur = conn_obj.cursor()
    cur.execute(sql, params)
    rows = cur.fetchall()
    cols = cur._cols
    return pd.DataFrame(rows, columns=cols)

# --- TELA DE ACESSO POR LOJA (EVITA CRUZAMENTO DE DADOS ENTRE COMERCIANTES) ---
if "loja_ativa" not in st.session_state:
    st.session_state.loja_ativa = ""

if not st.session_state.loja_ativa:
    st.title("🛒 PDV Pro — Acesso da Loja")
    st.write("Cada comerciante possui seu próprio ambiente isolado. Entre com o identificador e a senha da sua loja:")

    loja_input = st.text_input("Identificador da Loja (sem espaços):", placeholder="Ex: acougue_silva")
    senha_input = st.text_input("Senha de Acesso:", type="password", placeholder="Digite a senha da loja")

    if st.button("🔓 Entrar no Sistema", type="primary", use_container_width=True):
        loja_id = sanitizar_loja(loja_input)
        if not loja_id or len(loja_id) < 3:
            st.error("Digite um identificador de loja válido (mínimo 3 letras/números).")
        elif not senha_input.strip() or len(senha_input.strip()) < 4:
            st.error("Digite uma senha com pelo menos 4 caracteres.")
        else:
            conn_tmp = TursoConn()
            c_tmp = conn_tmp.cursor()
            c_tmp.execute('''CREATE TABLE IF NOT EXISTS config_loja (
                                loja_id TEXT PRIMARY KEY,
                                nome_exibicao TEXT,
                                senha_hash TEXT
                            )''')
            c_tmp.execute("SELECT nome_exibicao, senha_hash FROM config_loja WHERE loja_id = ?", (loja_id,))
            reg = c_tmp.fetchone()

            if reg is None:
                c_tmp.execute("INSERT INTO config_loja (loja_id, nome_exibicao, senha_hash) VALUES (?, ?, ?)",
                              (loja_id, loja_input.strip(), hash_senha(senha_input.strip())))
                conn_tmp.commit()
                conn_tmp.close()
                st.session_state.loja_ativa = loja_id
                st.session_state.loja_nome_exibicao = loja_input.strip()
                st.rerun()
            else:
                if reg[1] == hash_senha(senha_input.strip()):
                    conn_tmp.close()
                    st.session_state.loja_ativa = loja_id
                    st.session_state.loja_nome_exibicao = reg[0]
                    st.rerun()
                else:
                    conn_tmp.close()
                    st.error("❌ Senha incorreta para esta loja.")
    st.stop()

# --- BANCO DE DADOS NA NUVEM (TURSO) EXCLUSIVO DA LOJA LOGADA ---
conn = TursoConn(loja_id=st.session_state.loja_ativa)
c = conn.cursor()

def init_db():
    c.execute('''CREATE TABLE IF NOT EXISTS licenca (
                    loja_id TEXT PRIMARY KEY,
                    codigo_cliente INTEGER,
                    data_instalacao TEXT,
                    expira_em TEXT
                )''')
    c.execute('''CREATE TABLE IF NOT EXISTS caixa (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    loja_id TEXT,
                    status TEXT,
                    valor_abertura REAL,
                    data_abertura TEXT,
                    data_fechamento TEXT
                )''')
    c.execute('''CREATE TABLE IF NOT EXISTS movimentacoes_caixa (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    loja_id TEXT,
                    caixa_id INTEGER,
                    tipo TEXT,
                    valor REAL,
                    motivo TEXT,
                    data_hora TEXT
                )''')
    c.execute('''CREATE TABLE IF NOT EXISTS produtos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    loja_id TEXT,
                    nome TEXT,
                    preco REAL,
                    por_peso INTEGER,
                    controlar_estoque INTEGER,
                    estoque REAL
                )''')
    c.execute('''CREATE TABLE IF NOT EXISTS clientes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    loja_id TEXT,
                    nome TEXT,
                    telefone TEXT,
                    observacao TEXT,
                    data_cadastro TEXT,
                    UNIQUE(loja_id, nome)
                )''')
    c.execute('''CREATE TABLE IF NOT EXISTS vendas (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    loja_id TEXT,
                    caixa_id INTEGER,
                    itens TEXT,
                    subtotal REAL,
                    desconto REAL,
                    total REAL,
                    pagamento TEXT,
                    detalhes_pgto TEXT,
                    troco REAL,
                    cliente_fiado TEXT,
                    data_hora TEXT
                )''')
    c.execute('''CREATE TABLE IF NOT EXISTS fiado_pagamentos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    loja_id TEXT,
                    cliente TEXT,
                    valor_pago REAL,
                    data_hora TEXT
                )''')

    c.execute("PRAGMA table_info(vendas)")
    cols_vendas = [r[1] for r in c.fetchall()]
    for col, col_def in [
        ("subtotal", "REAL DEFAULT 0"),
        ("desconto", "REAL DEFAULT 0"),
        ("detalhes_pgto", "TEXT DEFAULT ''"),
        ("troco", "REAL DEFAULT 0"),
    ]:
        if col not in cols_vendas:
            c.execute(f"ALTER TABLE vendas ADD COLUMN {col} {col_def}")

    c.execute("SELECT * FROM licenca WHERE loja_id = ?", (st.session_state.loja_ativa,))
    if not c.fetchone():
        codigo = random.randint(1000, 9999)
        hoje = datetime.now()
        expira = hoje + timedelta(days=3)
        c.execute("INSERT INTO licenca (loja_id, codigo_cliente, data_instalacao, expira_em) VALUES (?, ?, ?, ?)",
                  (st.session_state.loja_ativa, codigo, hoje.strftime("%Y-%m-%d %H:%M:%S"), expira.strftime("%Y-%m-%d %H:%M:%S")))
    conn.commit()

init_db()

# --- CONTROLE DE LICENÇA E TOKEN (3 DIAS GRÁTIS + RENOVAÇÃO 30 DIAS) ---
def verificar_licenca():
    c.execute("SELECT codigo_cliente, expira_em FROM licenca WHERE loja_id = ?", (st.session_state.loja_ativa,))
    codigo_cliente, expira_str = c.fetchone()
    expira_dt = datetime.strptime(expira_str, "%Y-%m-%d %H:%M:%S")
    agora = datetime.now()
    dias_restantes = (expira_dt - agora).days
    token_esperado = codigo_cliente + (agora.month * 1000) + 30
    return agora <= expira_dt, codigo_cliente, expira_dt, dias_restantes, token_esperado

ativo, codigo_cli, expira_dt, dias_rest, token_correto = verificar_licenca()

if not ativo:
    st.error("🔒 Seu período de teste de 3 dias ou sua assinatura de 30 dias expirou!")
    st.info(f"Envie este **Código de Instalação** para o suporte liberar mais 30 dias: **`{codigo_cli}`**")

    token_digitado = st.number_input("Digite o Token de Liberação:", step=1, format="%d")
    if st.button("Ativar Sistema (30 Dias)", use_container_width=True):
        if token_digitado == token_correto:
            nova_expiracao = datetime.now() + timedelta(days=30)
            c.execute("UPDATE licenca SET expira_em = ? WHERE loja_id = ?", (nova_expiracao.strftime("%Y-%m-%d %H:%M:%S"), st.session_state.loja_ativa))
            conn.commit()
            st.success("✅ Sistema ativado por mais 30 dias! Recarregando...")
            st.rerun()
        else:
            st.error("❌ Token inválido. Verifique o código informado.")
    st.stop()

# --- CABEÇALHO DA LOJA E LOGOUT ---
top_l1, top_l2 = st.columns([4, 1])
top_l1.caption(f"🏪 Loja: **{st.session_state.get('loja_nome_exibicao', st.session_state.loja_ativa)}**")
if top_l2.button("🚪 Sair", use_container_width=True):
    st.session_state.loja_ativa = ""
    st.session_state.carrinho = []
    st.session_state.pagamentos_lancados = []
    st.rerun()

# --- NAVEGAÇÃO ATIVA ---
ITENS_MENU = [
    ("💰 Vender", "💰 Frente de Caixa (Vender)"),
    ("📦 Estoque", "📦 Produtos e Estoque"),
    ("👤 Clientes", "👤 Clientes (Fiado)"),
    ("📒 Fiado", "📒 Controle de Fiado"),
    ("📊 Relatório", "📊 Relatório Mensal"),
    ("🔐 Caixa", "🔐 Abertura / Fechamento de Caixa"),
    ("🔑 Token", "🔑 Renovar Token"),
]

if "menu_atual" not in st.session_state:
    st.session_state.menu_atual = "💰 Frente de Caixa (Vender)"

menu = st.session_state.menu_atual

c.execute("SELECT id, valor_abertura, data_abertura FROM caixa WHERE status = 'ABERTO' ORDER BY id DESC LIMIT 1")
caixa_aberto = c.fetchone()

if "carrinho" not in st.session_state:
    st.session_state.carrinho = []
if "add_counter" not in st.session_state:
    st.session_state.add_counter = 0

FORMAS_PGTO = [
    "Dinheiro",
    "Pix",
    "Cartão de Crédito",
    "Cartão de Débito",
    "Voucher",
    "Fiado (Crédito Loja)"
]

def formatar_qtd(qtd_val, unid):
    if unid == "kg":
        return f"{float(qtd_val):.3f} kg"
    if float(qtd_val).is_integer():
        return f"{int(round(float(qtd_val)))} un"
    return f"{float(qtd_val):.2f} un"

# ==========================================
# 1. FRENTE DE CAIXA (VENDER)
# ==========================================
if menu == "💰 Frente de Caixa (Vender)":
    st.header("💰 Frente de Caixa")

    if not caixa_aberto:
        st.warning("⚠️ O caixa está FECHADO. Vá em **'🔐 Caixa'** na barra inferior para iniciar o turno.")
    else:
        caixa_id, val_abertura, dt_abertura = caixa_aberto
        st.caption(f"Caixa #{caixa_id} aberto em {dt_abertura} | Troco inicial: R$ {val_abertura:.2f}")

        if "pagamentos_lancados" not in st.session_state:
            st.session_state.pagamentos_lancados = []
        if "pgto_counter" not in st.session_state:
            st.session_state.pgto_counter = 0

        df_prod = ler_df_turso("SELECT * FROM produtos ORDER BY nome ASC", conn)

        if df_prod.empty:
            st.info("Nenhum produto cadastrado ainda. Cadastre na aba **📦 Estoque**.")
        else:
            col1, col2 = st.columns([1.1, 1.25])
            cnt = st.session_state.add_counter

            with col1:
                st.subheader("Pesquisar e Adicionar Item")
                busca_nome = st.text_input(
                    "🔍 Digite o nome ou código (ID) para pesquisar:",
                    placeholder="Ex: coxão mole, arroz, refri...",
                    key=f"busca_{cnt}"
                )

                if busca_nome.strip():
                    termo = busca_nome.strip()
                    mask_nome = df_prod["nome"].str.contains(termo, case=False, na=False)
                    if termo.isdigit():
                        mask_id = df_prod["id"] == int(termo)
                        df_filtrado = df_prod[mask_nome | mask_id]
                    else:
                        df_filtrado = df_prod[mask_nome]
                else:
                    df_filtrado = df_prod

                if df_filtrado.empty:
                    st.warning("Nenhum produto encontrado com esse nome ou código.")
                else:
                    opcoes_prod = [
                        f"#{int(r['id'])} - {r['nome']} (R$ {float(r['preco']):.2f}/{'kg' if r['por_peso'] == 1 else 'un'})"
                        for _, r in df_filtrado.iterrows()
                    ]
                    escolha_label = st.selectbox(
                        "Produto encontrado:",
                        opcoes_prod,
                        key=f"sel_prod_{cnt}"
                    )
                    idx_sel = opcoes_prod.index(escolha_label)
                    dados_p = df_filtrado.iloc[idx_sel]

                    if int(dados_p["controlar_estoque"]) == 1:
                        est_atual = float(dados_p["estoque"])
                        unid_est = "kg" if int(dados_p["por_peso"]) == 1 else "un"
                        if est_atual < 0:
                            st.warning(f"⚖️ Estoque atual em **{formatar_qtd(est_atual, unid_est)}** (pendente de pesagem/entrada — venda liberada).")
                        else:
                            st.caption(f"Estoque atual: {formatar_qtd(est_atual, unid_est)}")

                    if int(dados_p["por_peso"]) == 1:
                        qtd = st.number_input(
                            "Peso (em Kg - ex: 1.000 para 1kg ou 0.350 para 350g):",
                            min_value=0.001,
                            value=1.000,
                            step=0.050,
                            format="%.3f",
                            key=f"qtd_peso_{cnt}"
                        )
                        unid_label = "kg"
                    else:
                        qtd = st.number_input(
                            "Quantidade (Unidades):",
                            min_value=1,
                            value=1,
                            step=1,
                            format="%d",
                            key=f"qtd_un_{cnt}"
                        )
                        unid_label = "un"

                    subtotal_item = round(float(dados_p["preco"]) * float(qtd), 2)
                    st.write(f"**Preço Unit/Kg:** R$ {float(dados_p['preco']):.2f} | **Subtotal do item:** R$ {subtotal_item:.2f}")

                    if st.button("➕ Adicionar ao Carrinho", use_container_width=True):
                        st.session_state.carrinho.append({
                            "id": int(dados_p["id"]),
                            "nome": str(dados_p["nome"]),
                            "qtd": float(qtd),
                            "unid": unid_label,
                            "preco_unit": float(dados_p["preco"]),
                            "subtotal": subtotal_item,
                            "controlar_estoque": int(dados_p["controlar_estoque"])
                        })
                        st.session_state.add_counter += 1
                        st.toast(f"✅ {dados_p['nome']} adicionado ao carrinho!")
                        st.rerun()

            with col2:
                st.subheader("🛒 Carrinho e Fechamento")
                if not st.session_state.carrinho:
                    st.write("Carrinho vazio.")
                    st.session_state.pagamentos_lancados = []
                else:
                    subtotal_venda = round(sum(item["subtotal"] for item in st.session_state.carrinho), 2)
                    for idx, item in enumerate(st.session_state.carrinho):
                        c_item, c_del = st.columns([4, 1])
                        c_item.write(f"• {item['nome']} ({formatar_qtd(item['qtd'], item['unid'])}) - **R$ {item['subtotal']:.2f}**")
                        if c_del.button("🗑️", key=f"del_{idx}"):
                            st.session_state.carrinho.pop(idx)
                            st.rerun()

                    st.markdown("---")
                    st.write(f"**Subtotal:** R$ {subtotal_venda:.2f}")

                    tipo_desc = st.radio("Desconto:", ["Sem desconto", "Valor (R$)", "Porcentagem (%)"], horizontal=True)
                    desconto_rs = 0.0
                    if tipo_desc == "Valor (R$)":
                        desconto_rs = st.number_input(
                            "Desconto em R$:",
                            min_value=0.0,
                            max_value=float(subtotal_venda),
                            value=0.0,
                            step=0.50
                        )
                    elif tipo_desc == "Porcentagem (%)":
                        pct_desc = st.number_input("Desconto (%):", min_value=0.0, max_value=100.0, value=0.0, step=1.0)
                        desconto_rs = round(subtotal_venda * (pct_desc / 100.0), 2)

                    total_final = max(0.0, round(subtotal_venda - desconto_rs, 2))
                    if desconto_rs > 0:
                        st.caption(f"Desconto aplicado: -R$ {desconto_rs:.2f}")
                    st.markdown(f"### Total da Nota: R$ {total_final:.2f}")

                    st.markdown("---")
                    st.markdown("### 💳 Recebimento e Pagamento")

                    p_cnt = st.session_state.pgto_counter
                    total_ja_recebido = round(sum(p["valor"] for p in st.session_state.pagamentos_lancados), 2)
                    restante_atual = round(total_final - total_ja_recebido, 2)
                    sugestao_valor = float(restante_atual) if restante_atual > 0 else float(total_final)

                    c.execute("SELECT nome FROM clientes ORDER BY nome ASC")
                    clientes_cadastrados = [row[0] for row in c.fetchall()]

                    lp1, lp2 = st.columns([1.2, 1])
                    forma_parcela = lp1.selectbox(
                        "Forma de pagamento:",
                        FORMAS_PGTO,
                        key=f"forma_parc_{p_cnt}"
                    )
                    valor_parcela = lp2.number_input(
                        "Quanto está recebendo (R$):",
                        min_value=0.01,
                        value=max(0.01, sugestao_valor),
                        step=1.0,
                        key=f"val_parc_{p_cnt}"
                    )

                    parcelas_credito = 1
                    if forma_parcela == "Cartão de Crédito":
                        parcelas_credito = st.selectbox(
                            "Quantidade de parcelas no Crédito:",
                            list(range(1, 13)),
                            format_func=lambda x: f"{x}x ({'À vista' if x == 1 else f'R$ {valor_parcela / x:.2f}/parcela'})",
                            key=f"parc_cred_{p_cnt}"
                        )

                    cliente_parcela = ""
                    novo_cli_parc = False
                    if forma_parcela == "Fiado (Crédito Loja)":
                        opcoes_cli = ["Selecione um cliente cadastrado...", "➕ Cadastrar Novo Cliente agora"] + clientes_cadastrados
                        escolha_cli = st.selectbox("Cliente do Fiado (Obrigatório):", opcoes_cli, key=f"cli_parc_{p_cnt}")
                        if escolha_cli == "➕ Cadastrar Novo Cliente agora":
                            cliente_parcela = st.text_input("Nome Completo do Cliente (Obrigatório):", key=f"novo_cli_txt_{p_cnt}")
                            novo_cli_parc = True
                        elif escolha_cli != "Selecione um cliente cadastrado...":
                            cliente_parcela = escolha_cli

                    if st.button("➕ Lançar Pagamento", use_container_width=True):
                        if forma_parcela == "Fiado (Crédito Loja)" and not cliente_parcela.strip():
                            st.error("🚫 Informe ou cadastre o nome do cliente para lançar no Fiado!")
                        else:
                            nome_cli_limpo = cliente_parcela.strip().upper() if forma_parcela == "Fiado (Crédito Loja)" else ""
                            st.session_state.pagamentos_lancados.append({
                                "forma": forma_parcela,
                                "valor": round(float(valor_parcela), 2),
                                "parcelas": int(parcelas_credito) if forma_parcela == "Cartão de Crédito" else 1,
                                "cliente": nome_cli_limpo,
                                "novo_cliente": novo_cli_parc
                            })
                            st.session_state.pgto_counter += 1
                            st.rerun()

                    if st.session_state.pagamentos_lancados:
                        st.write("**Pagamentos lançados nesta venda:**")
                        for i_p, p_item in enumerate(st.session_state.pagamentos_lancados):
                            extra_parc = f" [{p_item['parcelas']}x]" if p_item["forma"] == "Cartão de Crédito" else ""
                            extra_cli = f" ({p_item['cliente']})" if p_item["cliente"] else ""
                            col_p_txt, col_p_del = st.columns([4, 1])
                            col_p_txt.write(f"• **{p_item['forma']}**{extra_parc}{extra_cli}: R$ {p_item['valor']:.2f}")
                            if col_p_del.button("✖", key=f"rem_pgto_{i_p}"):
                                st.session_state.pagamentos_lancados.pop(i_p)
                                st.rerun()

                    valor_recebido = round(sum(p["valor"] for p in st.session_state.pagamentos_lancados), 2)
                    diferenca = round(valor_recebido - total_final, 2)
                    troco_final = diferenca if diferenca > 0 else 0.0
                    falta_receber = abs(diferenca) if diferenca < 0 else 0.0

                    m1, m2, m3 = st.columns(3)
                    render_card_valor(m1, "Total Recebido", f"R$ {valor_recebido:.2f}", "#4ADE80" if valor_recebido >= total_final and valor_recebido > 0 else "#FFFFFF")
                    render_card_valor(m2, "Falta Receber", f"R$ {falta_receber:.2f}", "#FACC15" if falta_receber > 0 else "#9CA3AF")
                    render_card_valor(m3, "Troco", f"R$ {troco_final:.2f}", "#38BDF8" if troco_final > 0 else "#9CA3AF")

                    if troco_final > 0:
                        st.success(f"🔄 **Troco a devolver:** R$ {troco_final:.2f}")
                    elif falta_receber > 0:
                        st.warning(f"⏳ **Ainda falta:** R$ {falta_receber:.2f}")
                    elif valor_recebido > 0:
                        st.info("✅ **Valor exato da nota atingido!**")

                    formas_unicas = []
                    for p_item in st.session_state.pagamentos_lancados:
                        if p_item["forma"] not in formas_unicas:
                            formas_unicas.append(p_item["forma"])

                    if len(formas_unicas) > 1:
                        opcao_fechamento_padrao = "Pagamento Misturado"
                    elif len(formas_unicas) == 1:
                        opcao_fechamento_padrao = formas_unicas[0]
                    else:
                        opcao_fechamento_padrao = "Dinheiro"

                    lista_opcoes_fechar = FORMAS_PGTO + ["Pagamento Misturado"]
                    idx_padrao = lista_opcoes_fechar.index(opcao_fechamento_padrao)
                    forma_fechamento_nota = st.selectbox(
                        "Opção de pagamento para fechar a nota:",
                        lista_opcoes_fechar,
                        index=idx_padrao
                    )

                    parcelas_fechamento = 1
                    if forma_fechamento_nota == "Cartão de Crédito":
                        parcelas_lancadas_cred = [p["parcelas"] for p in st.session_state.pagamentos_lancados if p["forma"] == "Cartão de Crédito"]
                        idx_parc_default = (parcelas_lancadas_cred[-1] - 1) if parcelas_lancadas_cred else 0
                        parcelas_fechamento = st.selectbox(
                            "Parcelas da nota no Crédito:",
                            list(range(1, 13)),
                            index=idx_parc_default,
                            format_func=lambda x: f"{x}x ({'À vista' if x == 1 else f'R$ {total_final / x:.2f}/parcela'})",
                            key="parc_fechamento_nota"
                        )

                    cliente_fiado_nota = ""
                    novo_cli_nota = False
                    tem_fiado = (forma_fechamento_nota == "Fiado (Crédito Loja)") or any(p["forma"] == "Fiado (Crédito Loja)" for p in st.session_state.pagamentos_lancados)

                    clientes_nas_parcelas = [p["cliente"] for p in st.session_state.pagamentos_lancados if p["cliente"]]
                    if clientes_nas_parcelas:
                        cliente_fiado_nota = clientes_nas_parcelas[-1]
                    elif tem_fiado:
                        opcoes_cli_n = ["Selecione um cliente cadastrado...", "➕ Cadastrar Novo Cliente agora"] + clientes_cadastrados
                        esc_n = st.selectbox("Cliente do Fiado para a nota (Obrigatório):", opcoes_cli_n, key="cli_nota_fiado")
                        if esc_n == "➕ Cadastrar Novo Cliente agora":
                            cliente_fiado_nota = st.text_input("Nome Completo do Cliente (Obrigatório):", key="txt_cli_nota_fiado")
                            novo_cli_nota = True
                        elif esc_n != "Selecione um cliente cadastrado...":
                            cliente_fiado_nota = esc_n
permitir_falta = False
                    if falta_receber > 0:
                        permitir_falta = st.checkbox("Fechar nota mesmo faltando valor (cobrar saldo pendente depois)")

                    if st.button("✅ Finalizar Venda", type="primary", use_container_width=True):
                        if not st.session_state.pagamentos_lancados:
                            st.error("🚫 Lance pelo menos uma forma de pagamento e o valor recebido antes de finalizar!")
                        elif tem_fiado and not cliente_fiado_nota.strip():
                            st.error("🚫 VENDA BLOQUEADA: O nome do cliente é obrigatório quando há Fiado na nota!")
                        elif falta_receber > 0 and not permitir_falta:
                            st.error(f"🚫 Ainda faltam R$ {falta_receber:.2f}. Lance o restante ou marque a opção para fechar com saldo pendente.")
                        else:
                            nome_final_cli = cliente_fiado_nota.strip().upper() if tem_fiado else ""
                            agora_str = datetime.now().strftime("%d/%m/%Y %H:%M:%S")

                            for p_item in st.session_state.pagamentos_lancados:
                                if p_item.get("novo_cliente") and p_item.get("cliente"):
                                    c.execute("INSERT OR IGNORE INTO clientes (nome, telefone, observacao, data_cadastro) VALUES (?, '', '', ?)",
                                              (p_item["cliente"], agora_str))
                            if novo_cli_nota and nome_final_cli:
                                c.execute("INSERT OR IGNORE INTO clientes (nome, telefone, observacao, data_cadastro) VALUES (?, '', '', ?)",
                                          (nome_final_cli, agora_str))

                            detalhes_pgto_str = " + ".join([
                                f"{p['forma']}{(' (' + str(p['parcelas']) + 'x)') if p['forma'] == 'Cartão de Crédito' else ''}{(' [' + p['cliente'] + ']') if p['cliente'] else ''}: R$ {p['valor']:.2f}"
                                for p in st.session_state.pagamentos_lancados
                            ])

                            pagamento_resumo_db = (
                                f"{forma_fechamento_nota} ({parcelas_fechamento}x)"
                                if forma_fechamento_nota == "Cartão de Crédito"
                                else forma_fechamento_nota
                            )

                            resumo_itens = ", ".join([
                                f"{i['nome']} ({i['qtd']:.3f}{i['unid']})" if i["unid"] == "kg" else f"{i['nome']} ({int(round(i['qtd']))}{i['unid']})"
                                for i in st.session_state.carrinho
                            ])

                            c.execute('''INSERT INTO vendas (caixa_id, itens, subtotal, desconto, total, pagamento, detalhes_pgto, troco, cliente_fiado, data_hora)
                                         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                                      (
                                          caixa_id,
                                          resumo_itens,
                                          subtotal_venda,
                                          desconto_rs,
                                          total_final,
                                          pagamento_resumo_db,
                                          detalhes_pgto_str,
                                          troco_final,
                                          nome_final_cli,
                                          agora_str
                                      ))

                            for i in st.session_state.carrinho:
                                if int(i["controlar_estoque"]) == 1:
                                    c.execute("UPDATE produtos SET estoque = ROUND(estoque - ?, 3) WHERE id = ?", (i["qtd"], i["id"]))

                            conn.commit()
                            st.session_state.carrinho = []
                            st.session_state.pagamentos_lancados = []
                            st.session_state.add_counter += 1
                            st.session_state.pgto_counter += 1
                            st.success(f"🎉 Venda fechada em {pagamento_resumo_db}! Total: R$ {total_final:.2f}" + (f" | Troco: R$ {troco_final:.2f}" if troco_final > 0 else ""))
                            st.rerun()

# ==========================================
# 2. PRODUTOS, ESTOQUE E MOVIMENTAÇÃO
# ==========================================
elif menu == "📦 Produtos e Estoque":
    st.header("📦 Cadastro de Produtos e Estoque")

    with st.expander("➕ Cadastrar Novo Produto", expanded=False):
        nome_p = st.text_input("Nome do Produto:", key="novo_prod_nome")
        col_p1, col_p2, col_p3 = st.columns(3)
        cod_p_custom = col_p1.number_input("Código / ID (0 = automático):", min_value=0, step=1, value=0, key="novo_prod_id")
        preco_p = col_p2.number_input("Preço (R$ por Unidade ou por Kg):", min_value=0.01, step=0.50, key="novo_prod_preco")
        por_peso = col_p3.checkbox("Vendido por Peso (Kg)?", key="novo_prod_peso")

        controlar_est = st.checkbox("Controlar Estoque deste produto?", value=True, key="novo_prod_ctrl")
        estoque_ini = 0.0
        if controlar_est:
            if por_peso:
                estoque_ini = float(st.number_input(
                    "Estoque inicial (em Kg - aceita negativo):",
                    value=0.0,
                    step=0.050,
                    format="%.3f",
                    key="novo_prod_est_kg"
                ))
            else:
                estoque_ini = float(st.number_input(
                    "Estoque inicial (em Unidades - aceita negativo):",
                    value=0,
                    step=1,
                    format="%d",
                    key="novo_prod_est_un"
                ))

        if st.button("Salvar Produto", type="primary", use_container_width=True):
            if not nome_p.strip():
                st.error("Digite o nome do produto.")
            else:
                if cod_p_custom > 0:
                    c.execute("SELECT id FROM produtos WHERE id = ?", (int(cod_p_custom),))
                    if c.fetchone():
                        st.error(f"🚫 Já existe um produto com o Código/ID #{int(cod_p_custom)}. Escolha outro número ou deixe 0.")
                    else:
                        c.execute('''INSERT INTO produtos (id, nome, preco, por_peso, controlar_estoque, estoque)
                                     VALUES (?, ?, ?, ?, ?, ?)''',
                                  (int(cod_p_custom), nome_p.strip(), float(preco_p), 1 if por_peso else 0, 1 if controlar_est else 0, float(estoque_ini)))
                        conn.commit()
                        st.success(f"Produto #{int(cod_p_custom)} - '{nome_p}' cadastrado!")
                        st.rerun()
                else:
                    c.execute('''INSERT INTO produtos (nome, preco, por_peso, controlar_estoque, estoque)
                                 VALUES (?, ?, ?, ?, ?)''',
                              (nome_p.strip(), float(preco_p), 1 if por_peso else 0, 1 if controlar_est else 0, float(estoque_ini)))
                    conn.commit()
                    st.success(f"Produto '{nome_p}' cadastrado!")
                    st.rerun()

    df_p = ler_df_turso("SELECT id, nome, preco, por_peso, controlar_estoque, estoque FROM produtos ORDER BY id ASC", conn)

    if not df_p.empty:
        st.markdown("---")
        st.subheader("⚖️ Entrada / Ajuste de Estoque (Adicionar ou Substituir)")
        opcoes_est = [
            f"#{int(r['id'])} - {r['nome']} | Atual: {formatar_qtd(r['estoque'], 'kg' if int(r['por_peso']) == 1 else 'un')}"
            for _, r in df_p.iterrows()
        ]
        escolha_est = st.selectbox("Escolha o produto para dar entrada ou ajustar estoque:", opcoes_est, key="sel_mov_est")
        idx_est = opcoes_est.index(escolha_est)
        prod_est = df_p.iloc[idx_est]

        eh_peso_est = (int(prod_est["por_peso"]) == 1)
        unid_est_sel = "kg" if eh_peso_est else "un"
        est_atual_sel = float(prod_est["estoque"])

        modo_est = st.radio(
            f"Como deseja atualizar o estoque ({'em Quilos - kg' if eh_peso_est else 'em Unidades - un'})?",
            ["➕ Adicionar (Somar ao estoque atual)", "🔄 Substituir (Definir valor total agora)"],
            horizontal=True,
            key="modo_mov_est"
        )

        if modo_est.startswith("➕"):
            if eh_peso_est:
                qtd_mov = st.number_input(
                    "Quantidade a ADICIONAR (em Kg):",
                    value=1.000,
                    step=0.050,
                    format="%.3f",
                    key="qtd_add_est_kg"
                )
                novo_est_prev = round(est_atual_sel + float(qtd_mov), 3)
            else:
                qtd_mov = st.number_input(
                    "Quantidade a ADICIONAR (em Unidades):",
                    value=1,
                    step=1,
                    format="%d",
                    key="qtd_add_est_un"
                )
                novo_est_prev = round(est_atual_sel + int(qtd_mov), 3)
        else:
            if eh_peso_est:
                qtd_mov = st.number_input(
                    "Novo valor TOTAL de estoque (em Kg - ex: 2.500):",
                    value=max(0.0, round(est_atual_sel, 3)),
                    step=0.050,
                    format="%.3f",
                    key="qtd_sub_est_kg"
                )
                novo_est_prev = round(float(qtd_mov), 3)
            else:
                valor_padrao_un = int(round(est_atual_sel)) if est_atual_sel > 0 else 0
                qtd_mov = st.number_input(
                    "Novo valor TOTAL de estoque (em Unidades - ex: 15):",
                    value=valor_padrao_un,
                    step=1,
                    format="%d",
                    key="qtd_sub_est_un"
                )
                novo_est_prev = float(int(qtd_mov))

        st.info(f"Estoque atual: **{formatar_qtd(est_atual_sel, unid_est_sel)}** → Novo estoque: **{formatar_qtd(novo_est_prev, unid_est_sel)}**")

        if st.button("💾 Confirmar Atualização de Estoque", use_container_width=True):
            c.execute("UPDATE produtos SET estoque = ?, controlar_estoque = 1 WHERE id = ?", (novo_est_prev, int(prod_est["id"])))
            conn.commit()
            st.success(f"Estoque de '{prod_est['nome']}' atualizado para {formatar_qtd(novo_est_prev, unid_est_sel)}!")
            st.rerun()

        st.markdown("---")
        st.subheader("✏️ Editar Produto (Nome, Código/ID, Preço ou Tipo)")
        opcoes_edit = [f"#{int(r['id'])} - {r['nome']} (R$ {float(r['preco']):.2f})" for _, r in df_p.iterrows()]
        escolha_edit = st.selectbox("Selecione o produto para editar:", opcoes_edit, key="sel_edit_prod")
        idx_edit = opcoes_edit.index(escolha_edit)
        prod_edit = df_p.iloc[idx_edit]
        id_antigo = int(prod_edit["id"])

        with st.form(key=f"form_edit_{id_antigo}"):
            col_e1, col_e2 = st.columns([2, 1])
            edit_nome = col_e1.text_input("Nome do Produto:", value=str(prod_edit["nome"]))
            edit_id = col_e2.number_input("Código / ID do Produto:", min_value=1, step=1, format="%d", value=id_antigo)

            col_e3, col_e4, col_e5 = st.columns(3)
            edit_preco = col_e3.number_input("Preço (R$):", min_value=0.01, step=0.50, value=float(prod_edit["preco"]))
            edit_por_peso = col_e4.checkbox("Vender por Peso (Kg)?", value=(int(prod_edit["por_peso"]) == 1))
            edit_ctrl_est = col_e5.checkbox("Controlar Estoque?", value=(int(prod_edit["controlar_estoque"]) == 1))

            if st.form_submit_button("✅ Salvar Alterações do Produto", type="primary", use_container_width=True):
                nome_limpo = edit_nome.strip()
                novo_id_int = int(edit_id)
                if not nome_limpo:
                    st.error("O nome do produto não pode ficar vazio.")
                else:
                    if novo_id_int != id_antigo:
                        c.execute("SELECT id FROM produtos WHERE id = ?", (novo_id_int,))
                        if c.fetchone():
                            st.error(f"🚫 O Código/ID #{novo_id_int} já está em uso por outro produto.")
                            st.stop()

                    c.execute('''UPDATE produtos
                                 SET id = ?, nome = ?, preco = ?, por_peso = ?, controlar_estoque = ?
                                 WHERE id = ?''',
                              (novo_id_int, nome_limpo, float(edit_preco), 1 if edit_por_peso else 0, 1 if edit_ctrl_est else 0, id_antigo))
                    conn.commit()
                    st.success(f"✅ Produto atualizado com sucesso! (Código #{novo_id_int} - {nome_limpo})")
                    st.rerun()

        with st.expander("🗑️ Excluir Produto"):
            st.warning(f"Excluir **#{id_antigo} - {prod_edit['nome']}** remove o item do cadastro de produtos.")
            if st.button("Confirmar Exclusão do Produto", key=f"btn_del_prod_{id_antigo}"):
                c.execute("DELETE FROM produtos WHERE id = ?", (id_antigo,))
                conn.commit()
                st.success("Produto excluído.")
                st.rerun()

    st.markdown("---")
    st.subheader("📋 Lista de Produtos e Estoque Atual")
    if not df_p.empty:
        df_p_show = df_p.copy()
        df_p_show["Código"] = df_p_show["id"].apply(lambda x: f"#{int(x)}")
        df_p_show["Preço"] = df_p_show["preco"].apply(lambda x: f"R$ {float(x):.2f}")
        df_p_show["Tipo"] = df_p_show["por_peso"].apply(lambda x: "Por Peso (Kg)" if int(x) == 1 else "Unidade")
        df_p_show["Estoque Atual"] = df_p_show.apply(
            lambda r: (
                formatar_qtd(r["estoque"], "kg" if int(r["por_peso"]) == 1 else "un")
                + (" ⚠️ NEGATIVO (PESAR)" if float(r["estoque"]) < 0 else (" ⚠️ BAIXO" if float(r["estoque"]) <= 5 else ""))
            ) if int(r["controlar_estoque"]) == 1 else "Não controlado",
            axis=1
        )
        st.dataframe(df_p_show[["Código", "nome", "Preço", "Tipo", "Estoque Atual"]], use_container_width=True, hide_index=True)

# ==========================================
# 3. CADASTRO DE CLIENTES (FIADO)
# ==========================================
elif menu == "👤 Clientes (Fiado)":
    st.header("👤 Cadastro de Clientes para Fiado")

    with st.expander("➕ Cadastrar Novo Cliente", expanded=True):
        nome_cli = st.text_input("Nome Completo do Cliente (Obrigatório):", placeholder="Ex: João da Silva")
        col_c1, col_c2 = st.columns(2)
        tel_cli = col_c1.text_input("Telefone / WhatsApp (Opcional):", placeholder="Ex: (86) 99999-9999")
        obs_cli = col_c2.text_input("Observação / Apelido / Endereço (Opcional):", placeholder="Ex: Vizinho da esquina")

        if st.button("Salvar Cliente", type="primary", use_container_width=True):
            nome_formatado = nome_cli.strip().upper()
            if not nome_formatado:
                st.error("⚠️ O nome do cliente é obrigatório!")
            else:
                c.execute("SELECT id FROM clientes WHERE nome = ?", (nome_formatado,))
                if c.fetchone():
                    st.warning(f"⚠️ O cliente **{nome_formatado}** já está cadastrado!")
                else:
                    c.execute("INSERT INTO clientes (nome, telefone, observacao, data_cadastro) VALUES (?, ?, ?, ?)",
                              (nome_formatado, tel_cli.strip(), obs_cli.strip(), datetime.now().strftime("%d/%m/%Y %H:%M:%S")))
                    conn.commit()
                    st.success(f"✅ Cliente **{nome_formatado}** cadastrado com sucesso!")
                    st.rerun()

    st.subheader("📋 Lista de Clientes Cadastrados")
    df_cli = ler_df_turso("SELECT id, nome, telefone, observacao, data_cadastro FROM clientes ORDER BY nome ASC", conn)
    if df_cli.empty:
        st.info("Nenhum cliente cadastrado ainda.")
    else:
        st.dataframe(df_cli, use_container_width=True, hide_index=True)

# ==========================================
# 4. CONTROLE DE FIADO (CRÉDITO LOJA)
# ==========================================
elif menu == "📒 Controle de Fiado":
    st.header("📒 Caderneta Digital (Fiado)")

    c.execute("SELECT nome FROM clientes ORDER BY nome ASC")
    clientes = [r[0] for r in c.fetchall()]

    if not clientes:
        st.info("Nenhum cliente cadastrado ainda. Cadastre na aba **👤 Clientes**.")
    else:
        cliente_busca = st.selectbox("Selecione ou pesquise o nome do cliente:", clientes)

        df_compras = ler_df_turso(
            "SELECT id, data_hora, itens, total, detalhes_pgto FROM vendas WHERE cliente_fiado = ? AND cliente_fiado != ''",
            conn, params=(cliente_busca,)
        )
        df_pgtos = ler_df_turso(
            "SELECT data_hora, valor_pago FROM fiado_pagamentos WHERE cliente = ?",
            conn, params=(cliente_busca,)
        )

        total_comprado = 0.0
        for _, row in df_compras.iterrows():
            det = str(row.get("detalhes_pgto", ""))
            m = re.search(r"Fiado.*?:\s*R\$\s*([\d.]+)", det)
            if m:
                total_comprado += float(m.group(1))
            else:
                total_comprado += float(row["total"])

        total_pago = df_pgtos["valor_pago"].sum() if not df_pgtos.empty else 0.0
        saldo_devedor = max(0.0, round(total_comprado - total_pago, 2))

        c1, c2, c3 = st.columns(3)
        render_card_valor(c1, "Total Comprado no Fiado", f"R$ {total_comprado:.2f}")
        render_card_valor(c2, "Total Já Pago", f"R$ {total_pago:.2f}", "#4ADE80")
        render_card_valor(c3, "Saldo Devedor Atual", f"R$ {saldo_devedor:.2f}", "#FACC15" if saldo_devedor > 0 else "#4ADE80")

        if saldo_devedor <= 0:
            st.success(f"🌟 **Tudo em dia e quitado!** O cliente **{cliente_busca}** não possui dívidas pendentes no fiado.")

        st.subheader(f"Histórico de Compras - {cliente_busca}")
        if df_compras.empty:
            st.write("Nenhuma compra registrada no fiado para este cliente.")
        else:
            st.dataframe(df_compras[["id", "data_hora", "itens", "total"]], use_container_width=True, hide_index=True)

        if saldo_devedor > 0:
            st.markdown("---")
            st.subheader("💵 Registrar Pagamento / Abater Dívida")
            val_abater = st.number_input("Valor pago pelo cliente (R$):", min_value=0.01, max_value=float(saldo_devedor), value=float(saldo_devedor))
            if st.button("Confirmar Pagamento do Fiado", type="primary"):
                c.execute("INSERT INTO fiado_pagamentos (cliente, valor_pago, data_hora) VALUES (?, ?, ?)",
                          (cliente_busca, val_abater, datetime.now().strftime("%d/%m/%Y %H:%M:%S")))
                conn.commit()
                st.success(f"Pagamento de R$ {val_abater:.2f} registrado para {cliente_busca}!")
                st.rerun()

# ==========================================
# 5. RELATÓRIO MENSAL (TOP 5 / TOP 10 + TODOS)
# ==========================================
elif menu == "📊 Relatório Mensal":
    st.header("📊 Relatório Mensal de Produtos")

    df_vendas_all = ler_df_turso("SELECT * FROM vendas", conn)
    if df_vendas_all.empty:
        st.info("Nenhuma venda registrada até o momento para gerar relatório mensal.")
    else:
        df_vendas_all["dt_parsed"] = pd.to_datetime(df_vendas_all["data_hora"], format="%d/%m/%Y %H:%M:%S", errors="coerce")
        df_vendas_all["mes_ano"] = df_vendas_all["dt_parsed"].dt.strftime("%m/%Y")
        meses_disponiveis = sorted(df_vendas_all["mes_ano"].dropna().unique().tolist(), reverse=True)

        col_r1, col_r2 = st.columns([1.5, 1])
        mes_escolhido = col_r1.selectbox("Mês de referência:", meses_disponiveis)
        qtd_ranking = col_r2.radio("Ranking:", ["Top 5", "Top 10"], horizontal=True)
        limite_top = 5 if qtd_ranking == "Top 5" else 10

        df_mes = df_vendas_all[df_vendas_all["mes_ano"] == mes_escolhido]

        resumo_prod = {}
        for _, v_row in df_mes.iterrows():
            itens_txt = str(v_row.get("itens", ""))
            total_v = float(v_row.get("total", 0.0))
            partes_itens = [p.strip() for p in itens_txt.split(",") if p.strip()]
            n_partes = max(1, len(partes_itens))
            rateio_valor = total_v / n_partes

            for p_str in partes_itens:
                match = re.match(r"^(.*?)\s*\(([\d.]+)(kg|un)\)$", p_str)
                if match:
                    p_nome = match.group(1).strip()
                    p_qtd = float(match.group(2))
                    p_unid = match.group(3)
                else:
                    p_nome = p_str
                    p_qtd = 1.0
                    p_unid = "un"

                if p_nome not in resumo_prod:
                    resumo_prod[p_nome] = {"Produto": p_nome, "Qtd / Peso": 0.0, "Unid": p_unid, "Faturamento (R$)": 0.0}
                resumo_prod[p_nome]["Qtd / Peso"] += p_qtd
                resumo_prod[p_nome]["Faturamento (R$)"] += rateio_valor

        if not resumo_prod:
            st.warning("Sem itens detalhados neste mês.")
        else:
            df_rank = pd.DataFrame(list(resumo_prod.values())).sort_values(by="Faturamento (R$)", ascending=False).reset_index(drop=True)
            df_rank["Posição"] = df_rank.index + 1
            df_rank["Qtd / Peso Formatada"] = df_rank.apply(
                lambda r: formatar_qtd(r["Qtd / Peso"], r["Unid"]),
                axis=1
            )
            df_rank["Faturamento Formatado"] = df_rank["Faturamento (R$)"].apply(lambda v: f"R$ {v:.2f}")

            st.subheader(f"🏆 {qtd_ranking} Produtos Mais Vendidos — {mes_escolhido}")
            df_top = df_rank.head(limite_top)
            st.dataframe(
                df_top[["Posição", "Produto", "Qtd / Peso Formatada", "Faturamento Formatado"]],
                use_container_width=True,
                hide_index=True
            )

            if "ver_todos_prod" not in st.session_state:
                st.session_state.ver_todos_prod = False

            label_btn = "🔽 Ocultar Todos os Produtos" if st.session_state.ver_todos_prod else "📋 Ver Todos os Produtos Vendidos"
            if st.button(label_btn, use_container_width=True):
                st.session_state.ver_todos_prod = not st.session_state.ver_todos_prod
                st.rerun()

            if st.session_state.ver_todos_prod:
                st.subheader(f"📦 Todos os Produtos Vendidos — {mes_escolhido} ({len(df_rank)} itens)")
                st.dataframe(
                    df_rank[["Posição", "Produto", "Qtd / Peso Formatada", "Faturamento Formatado"]],
                    use_container_width=True,
                    hide_index=True
                )

# ==========================================
# 6. ABERTURA, SANGRIA, REFORÇO E FECHAMENTO DE CAIXA
# ==========================================
elif menu == "🔐 Abertura / Fechamento de Caixa":
    st.header("🔐 Gestão de Caixa")

    if not caixa_aberto:
        st.subheader("Abrir Novo Caixa")
        valor_ini = st.number_input("Valor inicial em dinheiro (Troco na gaveta):", min_value=0.0, step=10.0)
        if st.button("🟢 Abrir Caixa Agora", type="primary", use_container_width=True):
            c.execute("INSERT INTO caixa (status, valor_abertura, data_abertura) VALUES ('ABERTO', ?, ?)",
                      (valor_ini, datetime.now().strftime("%d/%m/%Y %H:%M:%S")))
            conn.commit()
            st.success("Caixa aberto com sucesso!")
            st.rerun()
    else:
        caixa_id, val_abertura, dt_abertura = caixa_aberto
        st.info(f"🟢 **Caixa #{caixa_id} está ABERTO** desde {dt_abertura} | Fundo de troco: R$ {val_abertura:.2f}")

        df_vendas_turno = ler_df_turso("SELECT * FROM vendas WHERE caixa_id = ?", conn, params=(caixa_id,))
        df_movs_turno = ler_df_turso(
            "SELECT id, tipo, valor, motivo, data_hora FROM movimentacoes_caixa WHERE caixa_id = ? ORDER BY id DESC",
            conn, params=(caixa_id,)
        )

        st.markdown("---")
        st.subheader("💸 Sangria e Reforço de Caixa")
        tipo_mov = st.radio(
            "Tipo de movimentação:",
            ["Sangria (Retirada da gaveta)", "Reforço (Entrada na gaveta)"],
            horizontal=True,
            key="tipo_mov_caixa"
        )
        eh_sangria = tipo_mov.startswith("Sangria")

        m_col1, m_col2 = st.columns([1, 2])
        valor_mov = m_col1.number_input("Valor (R$):", min_value=0.01, value=10.0, step=1.0, key="val_mov_caixa")
        if eh_sangria:
            motivo_mov = m_col2.text_input(
                "Motivo da sangria (Obrigatório):",
                placeholder="Ex: Pagamento fornecedor, retirada para cofre...",
                key="motivo_sangria"
            )
        else:
            motivo_mov = m_col2.text_input(
                "Motivo do reforço (Opcional):",
                placeholder="Ex: Troco extra, moedas...",
                key="motivo_reforco"
            )

        if st.button(
            "➖ Registrar Sangria" if eh_sangria else "➕ Registrar Reforço",
            use_container_width=True,
            key="btn_reg_mov_caixa"
        ):
            if eh_sangria and not motivo_mov.strip():
                st.error("🚫 Informe o motivo da sangria! Ele é obrigatório.")
            else:
                motivo_salvar = motivo_mov.strip() if motivo_mov.strip() else ("Sem motivo informado" if not eh_sangria else "")
                c.execute(
                    "INSERT INTO movimentacoes_caixa (caixa_id, tipo, valor, motivo, data_hora) VALUES (?, ?, ?, ?, ?)",
                    (caixa_id, "SANGRIA" if eh_sangria else "REFORCO", round(float(valor_mov), 2), motivo_salvar, datetime.now().strftime("%d/%m/%Y %H:%M:%S"))
                )
                conn.commit()
                st.success(f"{'Sangria' if eh_sangria else 'Reforço'} de R$ {float(valor_mov):.2f} registrado!")
                st.rerun()

        if not df_movs_turno.empty:
            st.write("**Sangrias e Reforços do Turno:**")
            df_mov_show = df_movs_turno.copy()
            df_mov_show["Tipo"] = df_mov_show["tipo"].apply(lambda t: "➖ Sangria" if t == "SANGRIA" else "➕ Reforço")
            df_mov_show["Valor"] = df_mov_show.apply(
                lambda r: f"-R$ {float(r['valor']):.2f}" if r["tipo"] == "SANGRIA" else f"+R$ {float(r['valor']):.2f}",
                axis=1
            )
            st.dataframe(df_mov_show[["id", "data_hora", "Tipo", "Valor", "motivo"]], use_container_width=True, hide_index=True)

        total_sangrias = float(df_movs_turno[df_movs_turno["tipo"] == "SANGRIA"]["valor"].sum()) if not df_movs_turno.empty else 0.0
        total_reforcos = float(df_movs_turno[df_movs_turno["tipo"] == "REFORCO"]["valor"].sum()) if not df_movs_turno.empty else 0.0

        st.markdown("---")
        st.subheader("📊 Prévia / Relatório do Turno")

        totais_reais = {k: 0.0 for k in FORMAS_PGTO}
        total_trocos = 0.0
        total_geral = 0.0
        total_descontos = 0.0

        if not df_vendas_turno.empty:
            for _, v_row in df_vendas_turno.iterrows():
                det = str(v_row.get("detalhes_pgto", "")).strip()
                pag_simples = str(v_row.get("pagamento", "")).strip()
                tot_v = float(v_row.get("total", 0.0))

                if det:
                    for parte in det.split("+"):
                        m = re.search(r"^(Dinheiro|Pix|Cartão de Crédito|Cartão de Débito|Voucher|Fiado \(Crédito Loja\)).*?R\$\s*([\d.]+)", parte.strip())
                        if m:
                            forma_achada = m.group(1)
                            val_achado = float(m.group(2))
                            totais_reais[forma_achada] = round(totais_reais.get(forma_achada, 0.0) + val_achado, 2)
                else:
                    base_forma = re.sub(r"\s*\(\d+x\)$", "", pag_simples)
                    if base_forma in totais_reais:
                        totais_reais[base_forma] = round(totais_reais[base_forma] + tot_v, 2)

            total_trocos = float(df_vendas_turno["troco"].sum()) if "troco" in df_vendas_turno.columns else 0.0
            total_geral = float(df_vendas_turno["total"].sum())
            total_descontos = float(df_vendas_turno["desconto"].sum()) if "desconto" in df_vendas_turno.columns else 0.0

        troco_restante_gaveta = round(
            float(val_abertura) + totais_reais["Dinheiro"] - total_trocos + total_reforcos - total_sangrias,
            2
        )

        if df_vendas_turno.empty:
            st.write("Nenhuma venda realizada neste caixa ainda.")
        else:
            st.write("**1. Relatório Venda por Venda:**")
            cols_show = [c_name for c_name in ["id", "data_hora", "itens", "pagamento", "detalhes_pgto", "desconto", "troco", "cliente_fiado", "total"] if c_name in df_vendas_turno.columns]
            st.dataframe(df_vendas_turno[cols_show], use_container_width=True, hide_index=True)

        st.write("**2. Resumo Separado por Forma de Pagamento e Gaveta:**")
        g1, g2, g3 = st.columns(3)
        render_card_valor(g1, "💵 Troco / Dinheiro na Gaveta", f"R$ {troco_restante_gaveta:.2f}", "#4ADE80" if troco_restante_gaveta >= 0 else "#F87171")
        render_card_valor(g2, "➖ Sangrias / ➕ Reforços", f"-R$ {total_sangrias:.2f} / +R$ {total_reforcos:.2f}", "#FACC15")
        render_card_valor(g3, "📱 Pix", f"R$ {totais_reais['Pix']:.2f}")

        g4, g5, g6 = st.columns(3)
        render_card_valor(g4, "💳 Crédito + Débito", f"R$ {(totais_reais['Cartão de Crédito'] + totais_reais['Cartão de Débito']):.2f}")
        render_card_valor(g5, "🎟️ Voucher", f"R$ {totais_reais['Voucher']:.2f}")
        render_card_valor(g6, "📒 Fiado", f"R$ {totais_reais['Fiado (Crédito Loja)']:.2f}", "#FACC15")

        st.caption(
            f"Cálculo da gaveta: Troco inicial R$ {val_abertura:.2f} + Dinheiro vendas R$ {totais_reais['Dinheiro']:.2f} "
            f"- Trocos dados R$ {total_trocos:.2f} + Reforços R$ {total_reforcos:.2f} - Sangrias R$ {total_sangrias:.2f} "
            f"= R$ {troco_restante_gaveta:.2f}"
        )

        if not df_vendas_turno.empty:
            st.markdown(f"### 💰 Total Geral de Vendas (Todas as Formas): R$ {total_geral:.2f}")
            st.caption(f"Total em descontos no turno: R$ {total_descontos:.2f} | Total em trocos dados: R$ {total_trocos:.2f}")

        st.markdown("---")
        if st.button("🔴 FECHAR CAIXA E ENCERRAR TURNO", type="primary", use_container_width=True):
            c.execute("UPDATE caixa SET status = 'FECHADO', data_fechamento = ? WHERE id = ?",
                      (datetime.now().strftime("%d/%m/%Y %H:%M:%S"), caixa_id))
            conn.commit()
            st.success("🔒 Caixa fechado com sucesso! O relatório acima foi consolidado.")
            st.balloons()

# ==========================================
# 7. RENOVAR TOKEN ANTECIPADAMENTE
# ==========================================
elif menu == "🔑 Renovar Token":
    st.header("🔑 Licenciamento (30 Dias)")
    st.write(f"**Seu Código de Instalação:** `{codigo_cli}`")
    st.write(f"**Vencimento Atual:** {expira_dt.strftime('%d/%m/%Y %H:%M')}")

    novo_token = st.number_input("Insira o Token mensal para adicionar +30 dias:", step=1, format="%d")
    if st.button("Validar Token"):
        if novo_token == token_correto:
            nova_data = expira_dt + timedelta(days=30)
            c.execute("UPDATE licenca SET expira_em = ? WHERE id = 1", (nova_data.strftime("%Y-%m-%d %H:%M:%S"),))
            conn.commit()
            st.success(f"✅ Renovado! Nova validade: {nova_data.strftime('%d/%m/%Y')}")
        else:
            st.error("❌ Token incorreto.")

# ==========================================
# BARRA DE NAVEGAÇÃO INFERIOR (PARA CELULAR)
# ==========================================
st.markdown("---")
st.markdown(
    f'<div class="barra-inferior-label">Navegação do Aplicativo • Válido até {expira_dt.strftime("%d/%m/%Y")} • Cód: {codigo_cli}</div>',
    unsafe_allow_html=True
)

cols_nav = st.columns(len(ITENS_MENU))
for i_nav, (rotulo_curto, nome_tela) in enumerate(ITENS_MENU):
    tipo_btn = "primary" if menu == nome_tela else "secondary"
    if cols_nav[i_nav].button(rotulo_curto, key=f"nav_bot_{i_nav}", type=tipo_btn, use_container_width=True):
        st.session_state.menu_atual = nome_tela
        st.rerun()
# ==========================================
# 5. RELATÓRIO MENSAL (TOP 5 / TOP 10 + TODOS)
# ==========================================
elif menu == "📊 Relatório Mensal":
    st.header("📊 Relatório Mensal de Produtos")

    df_vendas_all = pd.read_sql_query("SELECT * FROM vendas", conn)
    if df_vendas_all.empty:
        st.info("Nenhuma venda registrada até o momento para gerar relatório mensal.")
    else:
        df_vendas_all["dt_parsed"] = pd.to_datetime(df_vendas_all["data_hora"], format="%d/%m/%Y %H:%M:%S", errors="coerce")
        df_vendas_all["mes_ano"] = df_vendas_all["dt_parsed"].dt.strftime("%m/%Y")
        meses_disponiveis = sorted(df_vendas_all["mes_ano"].dropna().unique().tolist(), reverse=True)

        col_r1, col_r2 = st.columns([1.5, 1])
        mes_escolhido = col_r1.selectbox("Mês de referência:", meses_disponiveis)
        qtd_ranking = col_r2.radio("Ranking:", ["Top 5", "Top 10"], horizontal=True)
        limite_top = 5 if qtd_ranking == "Top 5" else 10

        df_mes = df_vendas_all[df_vendas_all["mes_ano"] == mes_escolhido]

        resumo_prod = {}
        for _, v_row in df_mes.iterrows():
            itens_txt = str(v_row.get("itens", ""))
            total_v = float(v_row.get("total", 0.0))
            partes_itens = [p.strip() for p in itens_txt.split(",") if p.strip()]
            n_partes = max(1, len(partes_itens))
            rateio_valor = total_v / n_partes

            for p_str in partes_itens:
                match = re.match(r"^(.*?)\s*\(([\d.]+)(kg|un)\)$", p_str)
                if match:
                    p_nome = match.group(1).strip()
                    p_qtd = float(match.group(2))
                    p_unid = match.group(3)
                else:
                    p_nome = p_str
                    p_qtd = 1.0
                    p_unid = "un"

                if p_nome not in resumo_prod:
                    resumo_prod[p_nome] = {"Produto": p_nome, "Qtd / Peso": 0.0, "Unid": p_unid, "Faturamento (R$)": 0.0}
                resumo_prod[p_nome]["Qtd / Peso"] += p_qtd
                resumo_prod[p_nome]["Faturamento (R$)"] += rateio_valor

        if not resumo_prod:
            st.warning("Sem itens detalhados neste mês.")
        else:
            df_rank = pd.DataFrame(list(resumo_prod.values())).sort_values(by="Faturamento (R$)", ascending=False).reset_index(drop=True)
            df_rank["Posição"] = df_rank.index + 1
            df_rank["Qtd / Peso Formatada"] = df_rank.apply(
                lambda r: formatar_qtd(r["Qtd / Peso"], r["Unid"]),
                axis=1
            )
            df_rank["Faturamento Formatado"] = df_rank["Faturamento (R$)"].apply(lambda v: f"R$ {v:.2f}")

            st.subheader(f"🏆 {qtd_ranking} Produtos Mais Vendidos — {mes_escolhido}")
            df_top = df_rank.head(limite_top)
            st.dataframe(
                df_top[["Posição", "Produto", "Qtd / Peso Formatada", "Faturamento Formatado"]],
                use_container_width=True,
                hide_index=True
            )

            if "ver_todos_prod" not in st.session_state:
                st.session_state.ver_todos_prod = False

            label_btn = "🔽 Ocultar Todos os Produtos" if st.session_state.ver_todos_prod else "📋 Ver Todos os Produtos Vendidos"
            if st.button(label_btn, use_container_width=True):
                st.session_state.ver_todos_prod = not st.session_state.ver_todos_prod
                st.rerun()

            if st.session_state.ver_todos_prod:
                st.subheader(f"📦 Todos os Produtos Vendidos — {mes_escolhido} ({len(df_rank)} itens)")
                st.dataframe(
                    df_rank[["Posição", "Produto", "Qtd / Peso Formatada", "Faturamento Formatado"]],
                    use_container_width=True,
                    hide_index=True
                )

# ==========================================
# 6. ABERTURA, SANGRIA, REFORÇO E FECHAMENTO DE CAIXA
# ==========================================
elif menu == "🔐 Abertura / Fechamento de Caixa":
    st.header("🔐 Gestão de Caixa")

    if not caixa_aberto:
        st.subheader("Abrir Novo Caixa")
        valor_ini = st.number_input("Valor inicial em dinheiro (Troco na gaveta):", min_value=0.0, step=10.0)
        if st.button("🟢 Abrir Caixa Agora", type="primary", use_container_width=True):
            c.execute("INSERT INTO caixa (status, valor_abertura, data_abertura) VALUES ('ABERTO', ?, ?)",
                      (valor_ini, datetime.now().strftime("%d/%m/%Y %H:%M:%S")))
            conn.commit()
            st.success("Caixa aberto com sucesso!")
            st.rerun()
    else:
        caixa_id, val_abertura, dt_abertura = caixa_aberto
        st.info(f"🟢 **Caixa #{caixa_id} está ABERTO** desde {dt_abertura} | Fundo de troco: R$ {val_abertura:.2f}")

        df_vendas_turno = pd.read_sql_query("SELECT * FROM vendas WHERE caixa_id = ?", conn, params=(caixa_id,))
        df_movs_turno = pd.read_sql_query(
            "SELECT id, tipo, valor, motivo, data_hora FROM movimentacoes_caixa WHERE caixa_id = ? ORDER BY id DESC",
            conn, params=(caixa_id,)
        )

        st.markdown("---")
        st.subheader("💸 Sangria e Reforço de Caixa")
        tipo_mov = st.radio(
            "Tipo de movimentação:",
            ["Sangria (Retirada da gaveta)", "Reforço (Entrada na gaveta)"],
            horizontal=True,
            key="tipo_mov_caixa"
        )
        eh_sangria = tipo_mov.startswith("Sangria")

        m_col1, m_col2 = st.columns([1, 2])
        valor_mov = m_col1.number_input("Valor (R$):", min_value=0.01, value=10.0, step=1.0, key="val_mov_caixa")
        if eh_sangria:
            motivo_mov = m_col2.text_input(
                "Motivo da sangria (Obrigatório):",
                placeholder="Ex: Pagamento fornecedor, retirada para cofre...",
                key="motivo_sangria"
            )
        else:
            motivo_mov = m_col2.text_input(
                "Motivo do reforço (Opcional):",
                placeholder="Ex: Troco extra, moedas...",
                key="motivo_reforco"
            )

        if st.button(
            "➖ Registrar Sangria" if eh_sangria else "➕ Registrar Reforço",
            use_container_width=True,
            key="btn_reg_mov_caixa"
        ):
            if eh_sangria and not motivo_mov.strip():
                st.error("🚫 Informe o motivo da sangria! Ele é obrigatório.")
            else:
                motivo_salvar = motivo_mov.strip() if motivo_mov.strip() else ("Sem motivo informado" if not eh_sangria else "")
                c.execute(
                    "INSERT INTO movimentacoes_caixa (caixa_id, tipo, valor, motivo, data_hora) VALUES (?, ?, ?, ?, ?)",
                    (caixa_id, "SANGRIA" if eh_sangria else "REFORCO", round(float(valor_mov), 2), motivo_salvar, datetime.now().strftime("%d/%m/%Y %H:%M:%S"))
                )
                conn.commit()
                st.success(f"{'Sangria' if eh_sangria else 'Reforço'} de R$ {float(valor_mov):.2f} registrado!")
                st.rerun()

        if not df_movs_turno.empty:
            st.write("**Sangrias e Reforços do Turno:**")
            df_mov_show = df_movs_turno.copy()
            df_mov_show["Tipo"] = df_mov_show["tipo"].apply(lambda t: "➖ Sangria" if t == "SANGRIA" else "➕ Reforço")
            df_mov_show["Valor"] = df_mov_show.apply(
                lambda r: f"-R$ {float(r['valor']):.2f}" if r["tipo"] == "SANGRIA" else f"+R$ {float(r['valor']):.2f}",
                axis=1
            )
            st.dataframe(df_mov_show[["id", "data_hora", "Tipo", "Valor", "motivo"]], use_container_width=True, hide_index=True)

        total_sangrias = float(df_movs_turno[df_movs_turno["tipo"] == "SANGRIA"]["valor"].sum()) if not df_movs_turno.empty else 0.0
        total_reforcos = float(df_movs_turno[df_movs_turno["tipo"] == "REFORCO"]["valor"].sum()) if not df_movs_turno.empty else 0.0

        st.markdown("---")
        st.subheader("📊 Prévia / Relatório do Turno")

        totais_reais = {k: 0.0 for k in FORMAS_PGTO}
        total_trocos = 0.0
        total_geral = 0.0
        total_descontos = 0.0

        if not df_vendas_turno.empty:
            for _, v_row in df_vendas_turno.iterrows():
                det = str(v_row.get("detalhes_pgto", "")).strip()
                pag_simples = str(v_row.get("pagamento", "")).strip()
                tot_v = float(v_row.get("total", 0.0))

                if det:
                    for parte in det.split("+"):
                        m = re.search(r"^(Dinheiro|Pix|Cartão de Crédito|Cartão de Débito|Voucher|Fiado \(Crédito Loja\)).*?R\$\s*([\d.]+)", parte.strip())
                        if m:
                            forma_achada = m.group(1)
                            val_achado = float(m.group(2))
                            totais_reais[forma_achada] = round(totais_reais.get(forma_achada, 0.0) + val_achado, 2)
                else:
                    base_forma = re.sub(r"\s*\(\d+x\)$", "", pag_simples)
                    if base_forma in totais_reais:
                        totais_reais[base_forma] = round(totais_reais[base_forma] + tot_v, 2)

            total_trocos = float(df_vendas_turno["troco"].sum()) if "troco" in df_vendas_turno.columns else 0.0
            total_geral = float(df_vendas_turno["total"].sum())
            total_descontos = float(df_vendas_turno["desconto"].sum()) if "desconto" in df_vendas_turno.columns else 0.0

        troco_restante_gaveta = round(
            float(val_abertura) + totais_reais["Dinheiro"] - total_trocos + total_reforcos - total_sangrias,
            2
        )

        if df_vendas_turno.empty:
            st.write("Nenhuma venda realizada neste caixa ainda.")
        else:
            st.write("**1. Relatório Venda por Venda:**")
            cols_show = [c_name for c_name in ["id", "data_hora", "itens", "pagamento", "detalhes_pgto", "desconto", "troco", "cliente_fiado", "total"] if c_name in df_vendas_turno.columns]
            st.dataframe(df_vendas_turno[cols_show], use_container_width=True, hide_index=True)

        st.write("**2. Resumo Separado por Forma de Pagamento e Gaveta:**")
        g1, g2, g3 = st.columns(3)
        render_card_valor(g1, "💵 Troco / Dinheiro na Gaveta", f"R$ {troco_restante_gaveta:.2f}", "#4ADE80" if troco_restante_gaveta >= 0 else "#F87171")
        render_card_valor(g2, "➖ Sangrias / ➕ Reforços", f"-R$ {total_sangrias:.2f} / +R$ {total_reforcos:.2f}", "#FACC15")
        render_card_valor(g3, "📱 Pix", f"R$ {totais_reais['Pix']:.2f}")

        g4, g5, g6 = st.columns(3)
        render_card_valor(g4, "💳 Crédito + Débito", f"R$ {(totais_reais['Cartão de Crédito'] + totais_reais['Cartão de Débito']):.2f}")
        render_card_valor(g5, "🎟️ Voucher", f"R$ {totais_reais['Voucher']:.2f}")
        render_card_valor(g6, "📒 Fiado", f"R$ {totais_reais['Fiado (Crédito Loja)']:.2f}", "#FACC15")

        st.caption(
            f"Cálculo da gaveta: Troco inicial R$ {val_abertura:.2f} + Dinheiro vendas R$ {totais_reais['Dinheiro']:.2f} "
            f"- Trocos dados R$ {total_trocos:.2f} + Reforços R$ {total_reforcos:.2f} - Sangrias R$ {total_sangrias:.2f} "
            f"= R$ {troco_restante_gaveta:.2f}"
        )

        if not df_vendas_turno.empty:
            st.markdown(f"### 💰 Total Geral de Vendas (Todas as Formas): R$ {total_geral:.2f}")
            st.caption(f"Total em descontos no turno: R$ {total_descontos:.2f} | Total em trocos dados: R$ {total_trocos:.2f}")

        st.markdown("---")
        if st.button("🔴 FECHAR CAIXA E ENCERRAR TURNO", type="primary", use_container_width=True):
            c.execute("UPDATE caixa SET status = 'FECHADO', data_fechamento = ? WHERE id = ?",
                      (datetime.now().strftime("%d/%m/%Y %H:%M:%S"), caixa_id))
            conn.commit()
            st.success("🔒 Caixa fechado com sucesso! O relatório acima foi consolidado.")
            st.balloons()

# ==========================================
# 7. RENOVAR TOKEN ANTECIPADAMENTE
# ==========================================
elif menu == "🔑 Renovar Token":
    st.header("🔑 Licenciamento (30 Dias)")
    st.write(f"**Seu Código de Instalação:** `{codigo_cli}`")
    st.write(f"**Vencimento Atual:** {expira_dt.strftime('%d/%m/%Y %H:%M')}")

    novo_token = st.number_input("Insira o Token mensal para adicionar +30 dias:", step=1, format="%d")
    if st.button("Validar Token"):
        if novo_token == token_correto:
            nova_data = expira_dt + timedelta(days=30)
            c.execute("UPDATE licenca SET expira_em = ? WHERE id = 1", (nova_data.strftime("%Y-%m-%d %H:%M:%S"),))
            conn.commit()
            st.success(f"✅ Renovado! Nova validade: {nova_data.strftime('%d/%m/%Y')}")
        else:
            st.error("❌ Token incorreto.")

# ==========================================
# BARRA DE NAVEGAÇÃO INFERIOR (PARA CELULAR)
# ==========================================
st.markdown("---")
st.markdown(
    f'<div class="barra-inferior-label">Navegação do Aplicativo • Válido até {expira_dt.strftime("%d/%m/%Y")} • Cód: {codigo_cli}</div>',
    unsafe_allow_html=True
)

cols_nav = st.columns(len(ITENS_MENU))
for i_nav, (rotulo_curto, nome_tela) in enumerate(ITENS_MENU):
    tipo_btn = "primary" if menu == nome_tela else "secondary"
    if cols_nav[i_nav].button(rotulo_curto, key=f"nav_bot_{i_nav}", type=tipo_btn, use_container_width=True):
        st.session_state.menu_atual = nome_tela
        st.rerun()
