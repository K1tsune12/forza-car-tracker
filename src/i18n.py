"""
User interface translations: English, Brazilian Portuguese and Spanish.

Car data (names, types, countries, collections) stays as the game lists it in
English; only the app's own words are translated, plus the season names
("Launch", "Series 9").
"""

import re
import sys
import locale

LANGUAGES = (("en", "English"), ("pt", "Português (Brasil)"), ("es", "Español"))
LANGUAGE_CODES = tuple(code for code, _ in LANGUAGES)

_current = "en"


def detect_language():
    """The Windows display language if it is one we support, else English."""
    code = ""
    if sys.platform == "win32":
        try:
            import ctypes  # pylint: disable=import-outside-toplevel
            langid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            code = {0x16: "pt", 0x0A: "es"}.get(langid & 0x3FF, "")
        except (OSError, AttributeError):
            code = ""
    if not code:
        try:
            loc = (locale.getlocale()[0] or "").lower()
        except ValueError:
            loc = ""
        code = "pt" if loc.startswith("pt") else "es" if loc.startswith(("es", "spanish")) else ""
    return code or "en"


def set_language(code):
    global _current  # pylint: disable=global-statement
    _current = code if code in LANGUAGE_CODES else "en"


def get_language():
    return _current


def tr(key, **kw):
    """The text for `key` in the current language (English as fallback)."""
    text = STRINGS.get(_current, {}).get(key)
    if text is None:
        text = STRINGS["en"].get(key, key)
    return text.format(**kw) if kw else text


def season_name(name):
    """'Launch' / 'Series 9' in the current language; anything else unchanged."""
    if name == "Launch":
        return tr("season_launch")
    m = re.fullmatch(r"Series (\d+)", name or "")
    if m:
        return tr("season_n", n=m.group(1))
    return name or ""


def season_label(gd, name):
    """'Série 9 · Legendary Explorers' style label (titles are official names)."""
    s = gd.season_by_name.get(name) if gd else None
    if s and s.get("title"):
        return f"{season_name(name)} · {s['title']}"
    return season_name(name)


SEARCH_HELP_EN = """Type words to match any field or tag. Every term must match.

  ferrari 2024            words in any order
  "track toys"            an exact phrase
  -suv                    a minus excludes

Field filters (commas mean "any of"):
  make:ferrari,porsche    type:offroad        country:japan
  class:S1   class:A-S1   class:600-700       pi:>800
  year:2020-2024   year:>2000   year:1990s
  added:new   added:9   added:7-9   added:launch
  collection:seasonal   addon:none   tag:photo   tag:any
  is:owned   is:missing   is:new   is:tagged   is:carpass

Examples:
  added:new is:missing          what you still need from the newest series
  class:A-S1 -make:ferrari      A to S1 cars that are not Ferraris"""

SEARCH_HELP_PT = """Digite palavras para buscar em qualquer campo ou tag. Todos os termos
precisam bater.

  ferrari 2024            palavras em qualquer ordem
  "track toys"            frase exata
  -suv                    o sinal de menos exclui

Filtros por campo (vírgula significa "qualquer um"):
  marca:ferrari,porsche   tipo:offroad        pais:japan
  classe:S1   classe:A-S1   classe:600-700    pi:>800
  ano:2020-2024   ano:>2000   ano:1990s
  serie:novo   serie:9   serie:7-9   serie:lancamento
  colecao:seasonal   addon:none   tag:foto   tag:any
  status:tenho   status:falta   status:novo   status:carpass

Os nomes em inglês (make:, class:, added:, is:owned...) também funcionam.
Tipos, países e coleções são buscados como aparecem na tabela (em inglês).

Exemplos:
  serie:novo status:falta       o que falta da série mais nova
  classe:A-S1 -marca:ferrari    carros de A até S1 que não são Ferrari"""

SEARCH_HELP_ES = """Escribe palabras para buscar en cualquier campo o etiqueta. Todos los
términos deben coincidir.

  ferrari 2024            palabras en cualquier orden
  "track toys"            frase exacta
  -suv                    el signo menos excluye

Filtros por campo (la coma significa "cualquiera de"):
  marca:ferrari,porsche   tipo:offroad        pais:japan
  clase:S1   clase:A-S1   clase:600-700       pi:>800
  ano:2020-2024   ano:>2000   ano:1990s
  serie:nuevo   serie:9   serie:7-9   serie:lanzamiento
  coleccion:seasonal   addon:none   tag:foto   tag:any
  estado:tengo   estado:falta   estado:nuevo   estado:carpass

Los nombres en inglés (make:, class:, added:, is:owned...) también funcionan.
Tipos, países y colecciones se buscan como aparecen en la tabla (en inglés).

Ejemplos:
  serie:nuevo estado:falta      lo que te falta de la serie más nueva
  clase:A-S1 -marca:ferrari     coches de A a S1 que no son Ferrari"""


STRINGS = {
    "en": {
        # header
        "settings_btn": "⚙ Settings",
        "settings_tip": "Theme, language, tray, start with Windows, web access",
        "web_on": "🌐 Web: On", "web_off": "🌐 Web: Off",
        "web_tip": "Open this list on a phone, Steam Deck or browser\n"
                   "on the same network while the app is open",
        # toolbar
        "search_hint": "Search cars…   e.g. ferrari · make:porsche · class:A-S1 · "
                       "added:new · -suv",
        "clear_tip": "Clear the search and every filter",
        "help_tip": "Search tips: make:, class:, added:new, -word …",
        "show_all": "All", "show_owned": "Owned", "show_missing": "Missing",
        "new_btn": "★ New ({s})", "new_tip": "Only the cars added in the newest series",
        "filters_btn": "☰ Filters", "filters_btn_n": "☰ Filters ({n})",
        # actions
        "select": "Select", "all_visible": "All visible", "none": "None",
        "mark": "Mark", "owned_btn": "✓ Owned", "missing_btn": "✗ Missing",
        "owned_tip": "Mark the selected cars as owned",
        "missing_tip": "Mark the selected cars as not owned",
        "tags_btn": "🏷 Tags…", "tags_tip": "Add or remove tags on the selection",
        "export_btn": "⤓ Export ▾", "export_shown": "Shown cars (search results)…",
        "export_selected": "Selected cars…",
        "n_selected": "{n} selected",
        "hint_row": "Double-click toggles · Right-click for more · "
                    "Space toggles selection · Ctrl+F search",
        "showing": "Showing {shown} of {total} cars",
        "owned_count": "🚗  Cars owned: {owned} / {total}",
        "pct_complete": "{pct}% complete",
        # columns
        "col_owned": "Have", "col_added": "Added", "col_tags": "Tags",
        "col_Make": "Make", "col_Car Name": "Car Name", "col_Car Type": "Car Type",
        "col_Car Class": "Car Class", "col_Country": "Country",
        "col_Collection": "Collection", "col_Add-Ons": "Add-Ons",
        # filter panel
        "f_Make": "Make:", "f_Car Type": "Car Type:", "f_Country": "Country:",
        "f_Collection": "Collection:", "f_Add-Ons": "Add-Ons:", "f_tags": "Tags:",
        "f_class": "Class:", "f_year": "Year:", "f_added": "Added:", "to": "to",
        "filters_tip": "Tip: the search box understands filters too, like "
                       "make:ferrari,porsche  class:600-700  added:7-9  -suv",
        "clear_filters": "Clear filters",
        "summary_prefix": "Filters → ",
        "sum_Make": "Make", "sum_Car Type": "Car Type", "sum_Country": "Country",
        "sum_Collection": "Collection", "sum_Add-Ons": "Add-Ons", "sum_class": "Class",
        "sum_year": "Year", "sum_added": "Added", "sum_tag": "Tag",
        "all": "All", "any_tag": "(Any tag)", "no_tag": "(Untagged)",
        "newest_opt": "★ Newest ({s})", "post_opt": "Any series after launch",
        "season_launch": "Launch", "season_n": "Series {n}",
        # context menu
        "cm_owned": "✓ Mark owned", "cm_missing": "✗ Mark missing",
        "cm_tags": "🏷 Edit tags…", "cm_make": "Filter: make {v}", "cm_type": "Filter: {v}",
        "cm_class": "Filter: class {v}", "cm_added": "Filter: added in {v}",
        "cm_copy1": "Copy name", "cm_copyn": "Copy {n} names",
        "cm_columns": "Columns",
        # tags dialog
        "tags_title": "Tags: {n} car(s)", "tags_head": "Tags for {n} selected car(s)",
        "tags_in": "(in {have}/{n})", "tags_none": "No tags yet. Create one below.",
        "tags_new": "New tag:", "apply": "Apply", "cancel": "Cancel", "close": "Close",
        "ok": "OK", "tags_select_first": "Select one or more cars first.",
        # search help
        "help_title": "Search tips", "search_help": SEARCH_HELP_EN,
        # export
        "export_title": "Export", "export_nothing": "There is nothing to export.",
        "export_dialog": "Export cars to TXT", "export_txt": "Text file",
        "export_all_files": "All files", "export_error": "Export error",
        "export_done": "Exported {n} cars to:\n{path}",
        "export_results_head": "Search results", "export_selected_head": "Selected cars",
        # web dialog
        "web_title": "Web access",
        "web_head": "Open your list on a phone, Steam Deck or any browser",
        "web_sub": "Works on the same Wi-Fi / network while this app is open. "
                   "Changes sync both ways.",
        "web_is_on": "Web access is ON", "web_is_off": "Web access is OFF",
        "turn_on": "Turn on", "turn_off": "Turn off",
        "web_port_error": "Could not open port {port}: {err}. "
                          "Another program may be using it.",
        "web_step1": "1. Open this address:", "web_step2": "2. Enter this code once on "
                                                          "each device:",
        "copy": "Copy", "new_code": "New code",
        "web_new_code_note": "A new code signs every device out.",
        "web_firewall": "If Windows Firewall asks, allow access on private networks.",
        # settings dialog
        "set_title": "Settings", "set_appearance": "Appearance", "set_theme": "Theme",
        "theme_dark": "☾ Dark", "theme_light": "☀ Light", "set_language": "Language",
        "set_window": "Window", "min_tray": "Minimize to the tray",
        "min_tray_hint": "The minimize button hides the window. Click the tray icon\n"
                         "to bring it back.",
        "only_windows": "Only available on Windows.",
        "close_tray": "Keep running in the tray when closed",
        "close_tray_hint": "The X button hides the window, so web access stays on.\n"
                           "Quit from the tray icon menu.",
        "start_min": "Always start minimized",
        "start_min_hint": "Opens straight to the tray (or the taskbar when no tray\n"
                          "option is on).",
        "set_startup": "Startup", "start_windows": "Start with Windows",
        "start_windows_min": "Start minimized when Windows starts",
        "startup_error": "Could not change the Windows startup entry.",
        "set_web": "Web access", "web_state_on": "On", "web_state_off": "Off",
        "manage": "Manage…", "port": "Port", "port_invalid": "Use a number from 1024 "
                                                              "to 65535.",
        "port_set": "Port set to {port}.",
        "set_data": "Data", "data_where": "Progress, tags and settings are saved in:",
        "open_folder": "Open folder",
        "data_backups": "Every sync also keeps a copy here (newest 20):",
        "sync_err_internal": "Sync hit an unexpected error. It will try again by itself.",
        "sync_pair": "Pair a device…",
        "sync_pair_need_web": "Turn on Web access first: the device finds this PC through it.",
        "sync_pair_code": "Pairing code: {code} (valid until {until}, works once)",
        "sync_pair_hint": "On the Steam Deck: Forza Car Tracker, Settings, Find the PC "
                          "on the network, then type this code.",
        "open_backups": "Backups",
        # tray
        "tray_open": "Open Forza Car Tracker", "tray_web": "Web access", "tray_quit": "Quit",
        "sync_title": "Cloud sync (GitHub Gist)",
        "sync_desc": "Keeps owned cars, tags and preferences (language, theme, filters, "
                     "tray) the same on this PC, the Steam Deck plugin and other PCs, "
                     "through a secret gist on your GitHub account.",
        "sync_token_label": "GitHub token:",
        "sync_token_hint": "Only the gist permission is needed. The token is saved "
                           "encrypted on this PC.",
        "sync_create_token": "Create token…", "sync_connect": "Connect",
        "sync_connecting": "Connecting…", "sync_connected": "Connected as @{login}",
        "sync_last": "Last sync: {when}", "sync_never": "never",
        "sync_auto": "Syncs by itself a few seconds after each change and every 5 minutes.",
        "sync_now": "Sync now", "sync_syncing": "Syncing…", "sync_disconnect": "Disconnect",
        "sync_open_gist": "Open gist",
        "sync_err_auth": "GitHub refused the token. Check that it has the gist permission.",
        "sync_err_network": "Could not reach GitHub. Check the internet connection.",
        "sync_err_github": "GitHub returned an error. Try again in a moment.",
        "sync_err_format": "The sync file is damaged or was made by a newer version.",
        "error_title": "Forza Car Tracker - Error",
    },
    "pt": {
        "settings_btn": "⚙ Configurações",
        "settings_tip": "Tema, idioma, bandeja, iniciar com o Windows, acesso web",
        "web_on": "🌐 Web: Ligado", "web_off": "🌐 Web: Desligado",
        "web_tip": "Abra esta lista no celular, Steam Deck ou navegador\n"
                   "na mesma rede enquanto o app estiver aberto",
        "search_hint": "Buscar carros…   ex.: ferrari · marca:porsche · classe:A-S1 · "
                       "serie:novo · -suv",
        "clear_tip": "Limpar a busca e todos os filtros",
        "help_tip": "Dicas de busca: marca:, classe:, serie:novo, -palavra …",
        "show_all": "Todos", "show_owned": "Tenho", "show_missing": "Faltando",
        "new_btn": "★ Novos ({s})", "new_tip": "Só os carros da série mais nova",
        "filters_btn": "☰ Filtros", "filters_btn_n": "☰ Filtros ({n})",
        "select": "Selecionar", "all_visible": "Todos visíveis", "none": "Nenhum",
        "mark": "Marcar", "owned_btn": "✓ Tenho", "missing_btn": "✗ Falta",
        "owned_tip": "Marcar os carros selecionados como meus",
        "missing_tip": "Marcar os carros selecionados como faltando",
        "tags_btn": "🏷 Tags…", "tags_tip": "Adicionar ou remover tags da seleção",
        "export_btn": "⤓ Exportar ▾",
        "export_shown": "Carros exibidos (resultado da busca)…",
        "export_selected": "Carros selecionados…",
        "n_selected": "{n} selecionado(s)",
        "hint_row": "Duplo clique marca · Botão direito para mais · "
                    "Espaço marca a seleção · Ctrl+F busca",
        "showing": "Mostrando {shown} de {total} carros",
        "owned_count": "🚗  Carros na garagem: {owned} / {total}",
        "pct_complete": "{pct}% completo",
        "col_owned": "Tenho", "col_added": "Adicionado", "col_tags": "Tags",
        "col_Make": "Marca", "col_Car Name": "Carro", "col_Car Type": "Tipo",
        "col_Car Class": "Classe", "col_Country": "País",
        "col_Collection": "Coleção", "col_Add-Ons": "Extras",
        "f_Make": "Marca:", "f_Car Type": "Tipo:", "f_Country": "País:",
        "f_Collection": "Coleção:", "f_Add-Ons": "Extras:", "f_tags": "Tags:",
        "f_class": "Classe:", "f_year": "Ano:", "f_added": "Adicionado:", "to": "até",
        "filters_tip": "Dica: a busca também entende filtros, como "
                       "marca:ferrari,porsche  classe:600-700  serie:7-9  -suv",
        "clear_filters": "Limpar filtros",
        "summary_prefix": "Filtros → ",
        "sum_Make": "Marca", "sum_Car Type": "Tipo", "sum_Country": "País",
        "sum_Collection": "Coleção", "sum_Add-Ons": "Extras", "sum_class": "Classe",
        "sum_year": "Ano", "sum_added": "Adicionado", "sum_tag": "Tag",
        "all": "Todos", "any_tag": "(Qualquer tag)", "no_tag": "(Sem tag)",
        "newest_opt": "★ Mais nova ({s})", "post_opt": "Qualquer série após o lançamento",
        "season_launch": "Lançamento", "season_n": "Série {n}",
        "cm_owned": "✓ Marcar como meu", "cm_missing": "✗ Marcar como faltando",
        "cm_tags": "🏷 Editar tags…", "cm_make": "Filtrar: marca {v}",
        "cm_type": "Filtrar: {v}", "cm_class": "Filtrar: classe {v}",
        "cm_added": "Filtrar: adicionados na {v}",
        "cm_copy1": "Copiar nome", "cm_copyn": "Copiar {n} nomes",
        "cm_columns": "Colunas",
        "tags_title": "Tags: {n} carro(s)", "tags_head": "Tags de {n} carro(s) selecionado(s)",
        "tags_in": "(em {have}/{n})", "tags_none": "Nenhuma tag ainda. Crie uma abaixo.",
        "tags_new": "Nova tag:", "apply": "Aplicar", "cancel": "Cancelar",
        "close": "Fechar", "ok": "OK",
        "tags_select_first": "Selecione um ou mais carros primeiro.",
        "help_title": "Dicas de busca", "search_help": SEARCH_HELP_PT,
        "export_title": "Exportar", "export_nothing": "Não há nada para exportar.",
        "export_dialog": "Exportar carros para TXT", "export_txt": "Arquivo de texto",
        "export_all_files": "Todos os arquivos", "export_error": "Erro ao exportar",
        "export_done": "{n} carros exportados para:\n{path}",
        "export_results_head": "Resultado da busca",
        "export_selected_head": "Carros selecionados",
        "web_title": "Acesso web",
        "web_head": "Abra sua lista no celular, Steam Deck ou qualquer navegador",
        "web_sub": "Funciona na mesma rede Wi-Fi enquanto este app estiver aberto. "
                   "As mudanças sincronizam nos dois sentidos.",
        "web_is_on": "Acesso web LIGADO", "web_is_off": "Acesso web DESLIGADO",
        "turn_on": "Ligar", "turn_off": "Desligar",
        "web_port_error": "Não foi possível abrir a porta {port}: {err}. "
                          "Outro programa pode estar usando.",
        "web_step1": "1. Abra este endereço:",
        "web_step2": "2. Digite este código uma vez em cada aparelho:",
        "copy": "Copiar", "new_code": "Novo código",
        "web_new_code_note": "Um novo código desconecta todos os aparelhos.",
        "web_firewall": "Se o Firewall do Windows perguntar, permita em redes privadas.",
        "set_title": "Configurações", "set_appearance": "Aparência", "set_theme": "Tema",
        "theme_dark": "☾ Escuro", "theme_light": "☀ Claro", "set_language": "Idioma",
        "set_window": "Janela", "min_tray": "Minimizar para a bandeja",
        "min_tray_hint": "O botão minimizar esconde a janela. Clique no ícone da\n"
                         "bandeja para trazer de volta.",
        "only_windows": "Disponível só no Windows.",
        "close_tray": "Continuar na bandeja ao fechar",
        "close_tray_hint": "O X esconde a janela, e o acesso web continua ligado.\n"
                           "Para sair, use o menu do ícone da bandeja.",
        "start_min": "Sempre abrir minimizado",
        "start_min_hint": "Abre direto na bandeja (ou na barra de tarefas se nenhuma\n"
                          "opção de bandeja estiver ligada).",
        "set_startup": "Inicialização", "start_windows": "Iniciar com o Windows",
        "start_windows_min": "Abrir minimizado quando o Windows iniciar",
        "startup_error": "Não foi possível alterar a inicialização do Windows.",
        "set_web": "Acesso web", "web_state_on": "Ligado", "web_state_off": "Desligado",
        "manage": "Gerenciar…", "port": "Porta",
        "port_invalid": "Use um número de 1024 a 65535.",
        "port_set": "Porta alterada para {port}.",
        "set_data": "Dados", "data_where": "Progresso, tags e configurações ficam em:",
        "open_folder": "Abrir pasta",
        "data_backups": "Cada sincronização também guarda uma cópia aqui (as 20 últimas):",
        "sync_err_internal": "A sincronização teve um erro inesperado. Ela tenta de novo "
                             "sozinha.",
        "sync_pair": "Parear aparelho…",
        "sync_pair_need_web": "Ligue o Acesso web primeiro: é por ele que o aparelho acha "
                              "este PC.",
        "sync_pair_code": "Código de pareamento: {code} (vale até {until}, uma vez só)",
        "sync_pair_hint": "No Steam Deck: Forza Car Tracker, Configurações, Procurar o PC "
                          "na rede, e digite este código.",
        "open_backups": "Backups",
        "tray_open": "Abrir Forza Car Tracker", "tray_web": "Acesso web", "tray_quit": "Sair",
        "sync_title": "Sincronização na nuvem (GitHub Gist)",
        "sync_desc": "Mantém os carros marcados, as tags e as preferências (idioma, tema, "
                     "filtros, bandeja) iguais neste PC, no plugin do Steam Deck e em outros "
                     "PCs, usando um gist secreto na sua conta do GitHub.",
        "sync_token_label": "Token do GitHub:",
        "sync_token_hint": "Só precisa da permissão gist. O token fica guardado "
                           "criptografado neste PC.",
        "sync_create_token": "Criar token…", "sync_connect": "Conectar",
        "sync_connecting": "Conectando…", "sync_connected": "Conectado como @{login}",
        "sync_last": "Última sincronização: {when}", "sync_never": "nunca",
        "sync_auto": "Sincroniza sozinho alguns segundos depois de cada mudança e a cada "
                     "5 minutos.",
        "sync_now": "Sincronizar agora", "sync_syncing": "Sincronizando…",
        "sync_disconnect": "Desconectar", "sync_open_gist": "Abrir gist",
        "sync_err_auth": "O GitHub recusou o token. Confira se ele tem a permissão gist.",
        "sync_err_network": "Não foi possível falar com o GitHub. Confira a internet.",
        "sync_err_github": "O GitHub respondeu com erro. Tente de novo daqui a pouco.",
        "sync_err_format": "O arquivo de sincronização está corrompido ou é de uma versão "
                           "mais nova.",
        "error_title": "Forza Car Tracker - Erro",
    },
    "es": {
        "settings_btn": "⚙ Configuración",
        "settings_tip": "Tema, idioma, bandeja, inicio con Windows, acceso web",
        "web_on": "🌐 Web: Activo", "web_off": "🌐 Web: Inactivo",
        "web_tip": "Abre esta lista en el móvil, Steam Deck o navegador\n"
                   "en la misma red mientras la app esté abierta",
        "search_hint": "Buscar coches…   ej.: ferrari · marca:porsche · clase:A-S1 · "
                       "serie:nuevo · -suv",
        "clear_tip": "Borrar la búsqueda y todos los filtros",
        "help_tip": "Consejos de búsqueda: marca:, clase:, serie:nuevo, -palabra …",
        "show_all": "Todos", "show_owned": "Tengo", "show_missing": "Faltan",
        "new_btn": "★ Nuevos ({s})", "new_tip": "Solo los coches de la serie más nueva",
        "filters_btn": "☰ Filtros", "filters_btn_n": "☰ Filtros ({n})",
        "select": "Seleccionar", "all_visible": "Todos visibles", "none": "Ninguno",
        "mark": "Marcar", "owned_btn": "✓ Tengo", "missing_btn": "✗ Falta",
        "owned_tip": "Marcar los coches seleccionados como míos",
        "missing_tip": "Marcar los coches seleccionados como faltantes",
        "tags_btn": "🏷 Etiquetas…", "tags_tip": "Añadir o quitar etiquetas de la selección",
        "export_btn": "⤓ Exportar ▾",
        "export_shown": "Coches mostrados (resultados)…",
        "export_selected": "Coches seleccionados…",
        "n_selected": "{n} seleccionado(s)",
        "hint_row": "Doble clic marca · Clic derecho para más · "
                    "Espacio marca la selección · Ctrl+F buscar",
        "showing": "Mostrando {shown} de {total} coches",
        "owned_count": "🚗  Coches en el garaje: {owned} / {total}",
        "pct_complete": "{pct}% completado",
        "col_owned": "Tengo", "col_added": "Añadido", "col_tags": "Etiquetas",
        "col_Make": "Marca", "col_Car Name": "Coche", "col_Car Type": "Tipo",
        "col_Car Class": "Clase", "col_Country": "País",
        "col_Collection": "Colección", "col_Add-Ons": "Extras",
        "f_Make": "Marca:", "f_Car Type": "Tipo:", "f_Country": "País:",
        "f_Collection": "Colección:", "f_Add-Ons": "Extras:", "f_tags": "Etiquetas:",
        "f_class": "Clase:", "f_year": "Año:", "f_added": "Añadido:", "to": "a",
        "filters_tip": "Consejo: la búsqueda también entiende filtros, como "
                       "marca:ferrari,porsche  clase:600-700  serie:7-9  -suv",
        "clear_filters": "Borrar filtros",
        "summary_prefix": "Filtros → ",
        "sum_Make": "Marca", "sum_Car Type": "Tipo", "sum_Country": "País",
        "sum_Collection": "Colección", "sum_Add-Ons": "Extras", "sum_class": "Clase",
        "sum_year": "Año", "sum_added": "Añadido", "sum_tag": "Etiqueta",
        "all": "Todos", "any_tag": "(Cualquier etiqueta)", "no_tag": "(Sin etiqueta)",
        "newest_opt": "★ Más nueva ({s})", "post_opt": "Cualquier serie tras el lanzamiento",
        "season_launch": "Lanzamiento", "season_n": "Serie {n}",
        "cm_owned": "✓ Marcar como mío", "cm_missing": "✗ Marcar como faltante",
        "cm_tags": "🏷 Editar etiquetas…", "cm_make": "Filtrar: marca {v}",
        "cm_type": "Filtrar: {v}", "cm_class": "Filtrar: clase {v}",
        "cm_added": "Filtrar: añadidos en {v}",
        "cm_copy1": "Copiar nombre", "cm_copyn": "Copiar {n} nombres",
        "cm_columns": "Columnas",
        "tags_title": "Etiquetas: {n} coche(s)",
        "tags_head": "Etiquetas de {n} coche(s) seleccionado(s)",
        "tags_in": "(en {have}/{n})",
        "tags_none": "Aún no hay etiquetas. Crea una abajo.",
        "tags_new": "Nueva etiqueta:", "apply": "Aplicar", "cancel": "Cancelar",
        "close": "Cerrar", "ok": "OK",
        "tags_select_first": "Selecciona uno o más coches primero.",
        "help_title": "Consejos de búsqueda", "search_help": SEARCH_HELP_ES,
        "export_title": "Exportar", "export_nothing": "No hay nada para exportar.",
        "export_dialog": "Exportar coches a TXT", "export_txt": "Archivo de texto",
        "export_all_files": "Todos los archivos", "export_error": "Error al exportar",
        "export_done": "{n} coches exportados a:\n{path}",
        "export_results_head": "Resultados de búsqueda",
        "export_selected_head": "Coches seleccionados",
        "web_title": "Acceso web",
        "web_head": "Abre tu lista en el móvil, Steam Deck o cualquier navegador",
        "web_sub": "Funciona en la misma red Wi-Fi mientras esta app esté abierta. "
                   "Los cambios se sincronizan en ambos sentidos.",
        "web_is_on": "Acceso web ACTIVADO", "web_is_off": "Acceso web DESACTIVADO",
        "turn_on": "Activar", "turn_off": "Desactivar",
        "web_port_error": "No se pudo abrir el puerto {port}: {err}. "
                          "Puede que otro programa lo esté usando.",
        "web_step1": "1. Abre esta dirección:",
        "web_step2": "2. Escribe este código una vez en cada dispositivo:",
        "copy": "Copiar", "new_code": "Nuevo código",
        "web_new_code_note": "Un código nuevo desconecta todos los dispositivos.",
        "web_firewall": "Si el Firewall de Windows pregunta, permite el acceso en "
                        "redes privadas.",
        "set_title": "Configuración", "set_appearance": "Apariencia", "set_theme": "Tema",
        "theme_dark": "☾ Oscuro", "theme_light": "☀ Claro", "set_language": "Idioma",
        "set_window": "Ventana", "min_tray": "Minimizar a la bandeja",
        "min_tray_hint": "El botón minimizar oculta la ventana. Haz clic en el icono\n"
                         "de la bandeja para recuperarla.",
        "only_windows": "Solo disponible en Windows.",
        "close_tray": "Seguir en la bandeja al cerrar",
        "close_tray_hint": "La X oculta la ventana y el acceso web sigue activo.\n"
                           "Para salir, usa el menú del icono de la bandeja.",
        "start_min": "Abrir siempre minimizado",
        "start_min_hint": "Abre directamente en la bandeja (o en la barra de tareas\n"
                          "si no hay opciones de bandeja activas).",
        "set_startup": "Inicio", "start_windows": "Iniciar con Windows",
        "start_windows_min": "Abrir minimizado al iniciar Windows",
        "startup_error": "No se pudo cambiar el inicio de Windows.",
        "set_web": "Acceso web", "web_state_on": "Activo", "web_state_off": "Inactivo",
        "manage": "Gestionar…", "port": "Puerto",
        "port_invalid": "Usa un número de 1024 a 65535.",
        "port_set": "Puerto cambiado a {port}.",
        "set_data": "Datos", "data_where": "El progreso, las etiquetas y la configuración "
                                           "se guardan en:",
        "open_folder": "Abrir carpeta",
        "data_backups": "Cada sincronización también guarda una copia aquí (las 20 últimas):",
        "sync_err_internal": "La sincronización tuvo un error inesperado. Lo volverá a "
                             "intentar sola.",
        "sync_pair": "Emparejar dispositivo…",
        "sync_pair_need_web": "Activa primero el Acceso web: el dispositivo encuentra este "
                              "PC a través de él.",
        "sync_pair_code": "Código de emparejamiento: {code} (válido hasta las {until}, "
                          "una sola vez)",
        "sync_pair_hint": "En la Steam Deck: Forza Car Tracker, Configuración, Buscar el "
                          "PC en la red, y escribe este código.",
        "open_backups": "Copias",
        "tray_open": "Abrir Forza Car Tracker", "tray_web": "Acceso web",
        "tray_quit": "Salir",
        "sync_title": "Sincronización en la nube (GitHub Gist)",
        "sync_desc": "Mantiene los coches marcados, las etiquetas y las preferencias "
                     "(idioma, tema, filtros, bandeja) iguales en este PC, el plugin de "
                     "Steam Deck y otros PC, con un gist secreto en tu cuenta de GitHub.",
        "sync_token_label": "Token de GitHub:",
        "sync_token_hint": "Solo necesita el permiso gist. El token se guarda cifrado en "
                           "este PC.",
        "sync_create_token": "Crear token…", "sync_connect": "Conectar",
        "sync_connecting": "Conectando…", "sync_connected": "Conectado como @{login}",
        "sync_last": "Última sincronización: {when}", "sync_never": "nunca",
        "sync_auto": "Se sincroniza solo unos segundos después de cada cambio y cada "
                     "5 minutos.",
        "sync_now": "Sincronizar ahora", "sync_syncing": "Sincronizando…",
        "sync_disconnect": "Desconectar", "sync_open_gist": "Abrir gist",
        "sync_err_auth": "GitHub rechazó el token. Comprueba que tenga el permiso gist.",
        "sync_err_network": "No se pudo contactar con GitHub. Revisa la conexión a internet.",
        "sync_err_github": "GitHub devolvió un error. Inténtalo de nuevo en un momento.",
        "sync_err_format": "El archivo de sincronización está dañado o es de una versión "
                           "más nueva.",
        "error_title": "Forza Car Tracker - Error",
    },
}
