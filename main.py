import flet as ft
import json
import re
import urllib.request
import urllib.parse
from datetime import datetime, timedelta

API_URL = "https://kp-swiss-api.onrender.com/calculate"

DASHA_LORDS = ["Ke", "Ve", "Su", "Mo", "Ma", "Ra", "Ju", "Sa", "Me"]
DASHA_YEARS = [7, 20, 6, 10, 7, 18, 16, 19, 17]

CITIES = {
    "Mumbai (NSE)": ("19.0549", "72.8692"),
    "Vijayawada": ("16.5062", "80.6480"),
    "Hyderabad": ("17.3850", "78.4867"),
    "New Delhi": ("28.6139", "77.2090"),
    "Custom / Searched": ("", ""),
}

def norm360(d):
    return d % 360.0

# --- VIMSHOTTARI DASHA GENERATOR (DBASP - 5 LEVELS) ---
def generate_sub_periods(start_dt, duration_days, start_lord_idx):
    periods = []
    curr_dt = start_dt
    for i in range(9):
        idx = (start_lord_idx + i) % 9
        lord = DASHA_LORDS[idx]
        sub_days = duration_days * (DASHA_YEARS[idx] / 120.0)
        end_dt = curr_dt + timedelta(days=sub_days)
        periods.append({
            "lord": lord,
            "lord_idx": idx,
            "start": curr_dt,
            "end": end_dt,
            "days": sub_days
        })
        curr_dt = end_dt
    return periods

def get_mahadashas(moon_deg, birth_dt):
    total_mins = norm360(moon_deg) * 60.0
    nak_idx = int(total_mins // 800.0)
    start_lord_idx = nak_idx % 9
    rem_nak = total_mins % 800.0
    passed_fraction = rem_nak / 800.0

    first_dasha_years = DASHA_YEARS[start_lord_idx]
    days_per_year = 365.2425
    elapsed_days = passed_fraction * first_dasha_years * days_per_year
    curr_start = birth_dt - timedelta(days=elapsed_days)

    mahadashas = []
    for i in range(9):
        idx = (start_lord_idx + i) % 9
        lord = DASHA_LORDS[idx]
        dur_days = DASHA_YEARS[idx] * days_per_year
        end_dt = curr_start + timedelta(days=dur_days)
        mahadashas.append({
            "lord": lord,
            "lord_idx": idx,
            "start": curr_start,
            "end": end_dt,
            "days": dur_days
        })
        curr_start = end_dt
    return mahadashas

# --- WESTERN ASPECTS FOR 4-STEP THEORY ---
def get_western_aspects(target_planet, planets_deg_dict, orb=3.5):
    if target_planet not in planets_deg_dict:
        return {}
    t_deg = planets_deg_dict[target_planet]
    aspect_angles = {0: "Conj", 60: "Sext", 90: "Squ", 120: "Trin", 180: "Opp"}
    matched = {}
    for p, deg in planets_deg_dict.items():
        if p == target_planet:
            continue
        diff = abs((deg - t_deg + 180) % 360 - 180)
        for ang, name in aspect_angles.items():
            if abs(diff - ang) <= orb:
                matched[p] = name
                break
    return matched

# --- FLET MOBILE UI APPLICATION ---
def main(page: ft.Page):
    page.title = "KP Astrology Pro (Swiss Ephemeris)"
    page.theme_mode = ft.ThemeMode.SYSTEM
    page.padding = 0

    def is_dark_active():
        if page.theme_mode == ft.ThemeMode.DARK:
            return True
        if page.theme_mode == ft.ThemeMode.LIGHT:
            return False
        return page.platform_brightness == ft.Brightness.DARK

    app_title = ft.Text("KP Astrology Pro (Swiss Ephemeris)", size=17, weight=ft.FontWeight.BOLD)
    status_text = ft.Text("Ready (RVA NKPA & KP Horary 1-249)", size=12, weight=ft.FontWeight.W_500)
    selected_info = ft.Text("Tap any Planet/House, Dasha period, or 4-Step Theory below.", size=12, italic=True)
    loading_ring = ft.ProgressRing(width=20, height=20, stroke_width=2, visible=False)

    # --- 1. KEYBOARD DISMISS HANDLER ---
    dummy_focus = ft.TextField(width=1, height=1, opacity=0, read_only=True)

    def dismiss_keyboard(e=None):
        try:
            dummy_focus.focus()
            page.update()
        except Exception:
            pass

    def apply_theme_colors():
        dark = is_dark_active()
        page.bgcolor = "#000000" if dark else "#FFFFFF"
        app_title.color = ft.Colors.INDIGO_200 if dark else ft.Colors.INDIGO_900
        status_text.color = ft.Colors.BLUE_GREY_200 if dark else ft.Colors.BLUE_GREY_700
        selected_info.color = ft.Colors.CYAN_200 if dark else ft.Colors.INDIGO

    def on_theme_change(e):
        val = list(e.control.selected)[0]
        if val == "system":
            page.theme_mode = ft.ThemeMode.SYSTEM
        elif val == "light":
            page.theme_mode = ft.ThemeMode.LIGHT
        elif val == "dark":
            page.theme_mode = ft.ThemeMode.DARK
        apply_theme_colors()
        render_all()
        page.update()

    def on_brightness_change(e):
        if page.theme_mode == ft.ThemeMode.SYSTEM:
            apply_theme_colors()
            render_all()
            page.update()

    page.on_platform_brightness_change = on_brightness_change

    theme_selector = ft.SegmentedButton(
        selected={"system"},
        allow_multiple_selection=False,
        on_change=on_theme_change,
        segments=[
            ft.Segment(value="system", label=ft.Text("System", size=11), icon=ft.Icon(ft.Icons.BRIGHTNESS_AUTO, size=14)),
            ft.Segment(value="light", label=ft.Text("White", size=11), icon=ft.Icon(ft.Icons.LIGHT_MODE, size=14)),
            ft.Segment(value="dark", label=ft.Text("Black", size=11), icon=ft.Icon(ft.Icons.DARK_MODE, size=14)),
        ],
    )

    # --- 4. LOCATION SEARCH & GOOGLE MAPS PIN PARSER ---
    lat_input = ft.TextField(label="Latitude", value="19.0549", expand=True, dense=True)
    lon_input = ft.TextField(label="Longitude", value="72.8692", expand=True, dense=True)
    location_search_input = ft.TextField(
        label="Search City or Paste Google Maps Link / Coords",
        hint_text="e.g. Vijayawada or 16.5062, 80.6480",
        expand=True,
        dense=True,
    )

    def on_city_change(e):
        dismiss_keyboard()
        selected = city_dropdown.value
        if selected in CITIES and selected != "Custom / Searched":
            lat_val, lon_val = CITIES[selected]
            lat_input.value = lat_val
            lon_input.value = lon_val
            page.update()

    def on_manual_coord_change(e):
        city_dropdown.value = "Custom / Searched"
        page.update()

    lat_input.on_change = on_manual_coord_change
    lon_input.on_change = on_manual_coord_change

    def search_or_parse_location(e):
        dismiss_keyboard()
        query = location_search_input.value.strip()
        if not query:
            status_text.value = "Enter a city name or paste Google Maps link/coordinates."
            page.update()
            return

        coord_match = re.search(r'(@|q=|ll=|place/[^/]+/@)?(-?\d{1,2}\.\d+)[,\s]+(-?\d{1,3}\.\d+)', query)
        if coord_match:
            lat_val, lon_val = coord_match.group(2), coord_match.group(3)
            lat_input.value = str(round(float(lat_val), 6))
            lon_input.value = str(round(float(lon_val), 6))
            city_dropdown.value = "Custom / Searched"
            status_text.value = f"Extracted Coordinates: {lat_input.value}, {lon_input.value}"
            page.update()
            return

        if "goo.gl" in query or "maps.app" in query or query.startswith("http"):
            try:
                status_text.value = "Resolving Google Maps link..."
                page.update()
                req = urllib.request.Request(query, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=10) as resp:
                    final_url = resp.geturl()
                m = re.search(r'(@|q=|ll=|3d)(-?\d{1,2}\.\d+)(?:,|!4d)(-?\d{1,3}\.\d+)', final_url)
                if m:
                    lat_input.value = str(round(float(m.group(2)), 6))
                    lon_input.value = str(round(float(m.group(3)), 6))
                    city_dropdown.value = "Custom / Searched"
                    status_text.value = f"Google Maps Pin Loaded: {lat_input.value}, {lon_input.value}"
                    page.update()
                    return
            except Exception as ex:
                status_text.value = f"Map Link Error: {str(ex)}"
                page.update()
                return

        try:
            status_text.value = f"Searching '{query}' online..."
            page.update()
            encoded_q = urllib.parse.quote(query)
            geo_url = f"https://openstreetmap.org{encoded_q}&format=json&limit=1"
            req = urllib.request.Request(geo_url, headers={"User-Agent": "KPAstrologyProApp/1.0"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                results = json.loads(resp.read().decode("utf-8"))
            if results:
                lat_input.value = str(round(float(results[0]["lat"]), 4))
                lon_input.value = str(round(float(results[0]["lon"]), 4))
                city_dropdown.value = "Custom / Searched"
                disp_name = results[0].get("display_name", query).split(",")[0]
                status_text.value = f"Found: {disp_name} ({lat_input.value}, {lon_input.value})"
            else:
                status_text.value = f"Location '{query}' not found. Try another spelling."
        except Exception as ex:
            status_text.value = f"Location Search Error: {str(ex)}"
        page.update()

    search_loc_btn = ft.IconButton(
        icon=ft.Icons.SEARCH,
        tooltip="Search City / Extract Map Pin",
        bgcolor=ft.Colors.INDIGO_700,
        icon_color=ft.Colors.WHITE,
        on_click=search_or_parse_location,
    )

    city_dropdown = ft.Dropdown(
        label="Quick Preset Cities",
        value="Mumbai (NSE)",
        options=[ft.dropdown.Option(city) for city in CITIES.keys()],
        on_change=on_city_change,
        dense=True,
    )

    # --- 3. DATE CALENDAR PICKER & TIME DROPDOWNS ---
    now_init = datetime.now()
    selected_date_state = {"date": now_init.strftime("%Y-%m-%d")}

    date_btn = ft.ElevatedButton(
        text=f"Date: {selected_date_state['date']}",
        icon=ft.Icons.CALENDAR_MONTH,
        on_click=lambda e: page.open(date_picker),
        expand=True,
    )

    def on_date_picked(e):
        if date_picker.value:
            picked_str = date_picker.value.strftime("%Y-%m-%d")
            selected_date_state["date"] = picked_str
            date_btn.text = f"Date: {picked_str}"
            page.update()

    date_picker = ft.DatePicker(
        first_date=datetime(1900, 1, 1),
        last_date=datetime(2100, 12, 31),
        value=now_init,
        on_change=on_date_picked,
    )
    page.overlay.append(date_picker)

    hour_dropdown = ft.Dropdown(
        label="Hour",
        value="09",
        options=[ft.dropdown.Option(f"{h:02d}") for h in range(24)],
        on_change=lambda e: dismiss_keyboard(),
        expand=True,
        dense=True,
    )
    min_dropdown = ft.Dropdown(
        label="Min",
        value="15",
        options=[ft.dropdown.Option(f"{m:02d}") for m in range(60)],
        on_change=lambda e: dismiss_keyboard(),
        expand=True,
        dense=True,
    )
    sec_dropdown = ft.Dropdown(
        label="Sec",
        value="00",
        options=[ft.dropdown.Option(f"{s:02d}") for s in range(60)],
        on_change=lambda e: dismiss_keyboard(),
        expand=True,
        dense=True,
    )

    # --- 2. RVA NKPA + GEOCENTRIC OPTIONS ---
    ayanamsa_dropdown = ft.Dropdown(
        label="Ayanamsa",
        value="KP_NKPA",
        options=[
            ft.dropdown.Option("KP_NKPA", "KP New (NKPA - RVA)"),
            ft.dropdown.Option("KP_NEW", "KP New (VP291)"),
            ft.dropdown.Option("KP_OLD", "KP Old (Original)"),
        ],
        on_change=lambda e: dismiss_keyboard(),
        expand=True,
        dense=True,
    )

    node_dropdown = ft.Dropdown(
        label="Rahu/Ketu",
        value="MEAN",
        options=[
            ft.dropdown.Option("MEAN", "Mean Node"),
            ft.dropdown.Option("TRUE", "True Node"),
        ],
        on_change=lambda e: dismiss_keyboard(),
        expand=True,
        dense=True,
    )

    geocentric_switch = ft.Switch(
        label="Geocentric Lat",
        value=False,
        on_change=lambda e: dismiss_keyboard(),
    )

    # --- 8. KP HORARY NUMBER INPUT (BY DEFAULT EMPTY = NORMAL CHART) ---
    horary_input = ft.TextField(
        label="Horary No (1-249)",
        hint_text="Leave empty for Normal Chart",
        value="",
        keyboard_type=ft.KeyboardType.NUMBER,
        expand=True,
        dense=True,
    )

    def clear_horary(e):
        dismiss_keyboard()
        horary_input.value = ""
        page.update()

    clear_horary_btn = ft.IconButton(
        icon=ft.Icons.CLEAR,
        tooltip="Clear Horary Number (Switch to Normal Mode)",
        on_click=clear_horary,
    )

    horary_banner = ft.Container(
        content=ft.Text("", size=13, weight=ft.FontWeight.BOLD, color=ft.Colors.WHITE),
        bgcolor=ft.Colors.TEAL_700,
        padding=ft.padding.symmetric(horizontal=10, vertical=6),
        border_radius=6,
        visible=False,
    )

    state = {
        "highlight": None,
        "dasha_planets": set(),
        "dasha_node_key": None,
        "step_primary": None,
        "step_aspects": {},
        "selected_step": None,
        "selected_house": None,
        "rp_data": [],
        "houses_data": [],
        "planets_data": [],
        "planets_deg": {},
        "planets_lords": {},
        "cusps_lords": [],
        "mahadashas": [],
        "expanded_nodes": set(),
        "chart_dt": datetime.now(),
        "is_horary": False,
    }

    rp_table_container = ft.Column()
    houses_table_container = ft.Column()
    planets_table_container = ft.Column()
    four_step_container = ft.Column()
    vimshottari_container = ft.Column()

    def normalize_token(text):
        return text.replace(" (R)", "").strip()

    def clear_all_highlights():
        state["highlight"] = None
        state["dasha_planets"] = set()
        state["dasha_node_key"] = None
        state["step_primary"] = None
        state["step_aspects"] = {}
        state["selected_step"] = None
        state["selected_house"] = None

    def on_word_tap(raw_word):
        dismiss_keyboard()
        token = normalize_token(raw_word)
        if not token or token == "-":
            return
        prev_hl = state["highlight"]
        clear_all_highlights()

        if prev_hl == token:
            selected_info.value = "Highlight cleared."
        else:
            state["highlight"] = token
            selected_info.value = f"Highlighted: {token} (Tap again to clear)"
        render_all()
        page.update()

    # --- 6. COLOR-CODED ASPECTS & GLOBAL HIGHLIGHTS ---
    def get_aspect_colors(aspect_name, dark):
        if aspect_name == "Conj":
            return (ft.Colors.ORANGE_700 if dark else ft.Colors.ORANGE_400), ft.Colors.WHITE
        elif aspect_name == "Opp":
            return (ft.Colors.RED_700 if dark else ft.Colors.RED_400), ft.Colors.WHITE
        elif aspect_name == "Trin":
            return (ft.Colors.BLUE_700 if dark else ft.Colors.BLUE_400), ft.Colors.WHITE
        elif aspect_name == "Squ":
            return (ft.Colors.PURPLE_700 if dark else ft.Colors.PURPLE_400), ft.Colors.WHITE
        elif aspect_name == "Sext":
            return (ft.Colors.TEAL_700 if dark else ft.Colors.TEAL_400), ft.Colors.WHITE
        return (ft.Colors.BLUE_800 if dark else ft.Colors.LIGHT_BLUE_200), ft.Colors.WHITE

    def make_cell(text, is_header=False, width=None):
        dark = is_dark_active()
        token = normalize_token(text)
        tokens_in_cell = [t.strip() for t in token.split(",")]

        is_word_hl = (not is_header) and (state["highlight"] is not None) and (state["highlight"] in tokens_in_cell)
        is_dasha_hl = (not is_header) and bool(state["dasha_planets"]) and any(t in state["dasha_planets"] for t in tokens_in_cell)
        is_step_pri = (not is_header) and (state["step_primary"] is not None) and (token == state["step_primary"])
        is_step_asp = (not is_header) and (token in state["step_aspects"])

        if is_step_pri:
            bg_color = ft.Colors.GREEN_600 if dark else ft.Colors.GREEN_500
            txt_color = ft.Colors.WHITE
        elif is_step_asp:
            bg_color, txt_color = get_aspect_colors(state["step_aspects"][token], dark)
        elif is_dasha_hl:
            bg_color = ft.Colors.DEEP_PURPLE_600 if dark else ft.Colors.DEEP_PURPLE_300
            txt_color = ft.Colors.WHITE if dark else ft.Colors.BLACK
        elif is_word_hl:
            bg_color = ft.Colors.AMBER_600 if dark else ft.Colors.AMBER_300
            txt_color = ft.Colors.BLACK
        elif is_header:
            bg_color = ft.Colors.INDIGO_900 if dark else ft.Colors.INDIGO_100
            txt_color = ft.Colors.INDIGO_100 if dark else ft.Colors.INDIGO_900
        else:
            bg_color = ft.Colors.TRANSPARENT
            if "(R)" in text:
                txt_color = ft.Colors.RED_300 if dark else ft.Colors.RED_700
            elif text == "True":
                txt_color = ft.Colors.GREEN_300 if dark else ft.Colors.GREEN_800
            else:
                txt_color = ft.Colors.WHITE70 if dark else ft.Colors.BLACK87

        weight = ft.FontWeight.BOLD if (is_header or is_word_hl or is_dasha_hl or is_step_pri or is_step_asp or text == "True" or token.startswith("H") or len(token) == 2) else ft.FontWeight.NORMAL

        return ft.Container(
            content=ft.Text(text, size=11, weight=weight, color=txt_color, text_align=ft.TextAlign.CENTER),
            bgcolor=bg_color,
            padding=ft.padding.symmetric(horizontal=3, vertical=5),
            border_radius=4,
            width=width,
            on_click=(lambda e, w=text: on_word_tap(w)) if not is_header else None,
        )

    def apply_4step_highlight():
        step = state["selected_step"]
        h_num = state["selected_house"]
        if not step or not h_num or not state["cusps_lords"]:
            return

        _, _, csl, _, _ = state["cusps_lords"][h_num - 1]
        csl_stl = state["planets_lords"][csl][1]
        csl_sbl = state["planets_lords"][csl][2]
        csl_sbl_stl = state["planets_lords"][csl_sbl][1]

        if step == 1:
            target = csl
            desc = f"Step 1 (CSL of H{h_num}): {target}"
        elif step == 2:
            target = csl_stl
            desc = f"Step 2 (Star Lord of CSL {csl}): {target}"
        elif step == 3:
            target = csl_sbl
            desc = f"Step 3 (Sub Lord of CSL {csl}): {target}"
        else:
            target = csl_sbl_stl
            desc = f"Step 4 (Star Lord of Sub {csl_sbl}): {target}"

        aspects = get_western_aspects(target, state["planets_deg"], orb=3.5)
        state["highlight"] = None
        state["dasha_planets"] = set()
        state["dasha_node_key"] = None
        state["step_primary"] = target
        state["step_aspects"] = aspects

        asp_str = ", ".join([f"{p} ({a})" for p, a in aspects.items()]) if aspects else "None"
        selected_info.value = f"{desc} [Green] | Aspects: {asp_str}"

    def on_step_click(step_num):
        dismiss_keyboard()
        state["selected_step"] = step_num
        if state["selected_house"] is None:
            state["selected_house"] = 1
        apply_4step_highlight()
        render_all()
        page.update()

    def on_house_btn_click(h_num):
        dismiss_keyboard()
        state["selected_house"] = h_num
        if state["selected_step"] is None:
            state["selected_step"] = 1
        apply_4step_highlight()
        render_all()
        page.update()

    def render_4step_panel():
        if not state["houses_data"]:
            return
        dark = is_dark_active()

        step_btns = []
        for s in range(1, 5):
            is_sel = (state["selected_step"] == s)
            step_btns.append(
                ft.ElevatedButton(
                    text=f"Step {s}",
                    bgcolor=ft.Colors.GREEN_700 if is_sel else (ft.Colors.GREY_800 if dark else ft.Colors.BLUE_GREY_100),
                    color=ft.Colors.WHITE if (is_sel or dark) else ft.Colors.BLACK87,
                    on_click=lambda e, sn=s: on_step_click(sn),
                    style=ft.ButtonStyle(padding=ft.padding.symmetric(horizontal=10, vertical=6)),
                )
            )

        house_btns_row1 = []
        house_btns_row2 = []
        for h in range(1, 13):
            is_sel = (state["selected_house"] == h)
            btn = ft.ElevatedButton(
                text=f"{h}",
                width=46,
                height=34,
                bgcolor=ft.Colors.INDIGO_600 if is_sel else (ft.Colors.GREY_900 if dark else ft.Colors.INDIGO_50),
                color=ft.Colors.WHITE if (is_sel or dark) else ft.Colors.INDIGO_900,
                on_click=lambda e, hn=h: on_house_btn_click(hn),
                style=ft.ButtonStyle(padding=0),
            )
            if h <= 6:
                house_btns_row1.append(btn)
            else:
                house_btns_row2.append(btn)

        legend = ft.Row(
            [
                ft.Container(content=ft.Text("Step", size=10, color=ft.Colors.WHITE), bgcolor=ft.Colors.GREEN_600, padding=3, border_radius=3),
                ft.Container(content=ft.Text("Conj", size=10, color=ft.Colors.WHITE), bgcolor=ft.Colors.ORANGE_700, padding=3, border_radius=3),
                ft.Container(content=ft.Text("Opp", size=10, color=ft.Colors.WHITE), bgcolor=ft.Colors.RED_700, padding=3, border_radius=3),
                ft.Container(content=ft.Text("Trin", size=10, color=ft.Colors.WHITE), bgcolor=ft.Colors.BLUE_700, padding=3, border_radius=3),
                ft.Container(content=ft.Text("Squ", size=10, color=ft.Colors.WHITE), bgcolor=ft.Colors.PURPLE_700, padding=3, border_radius=3),
                ft.Container(content=ft.Text("Sext", size=10, color=ft.Colors.WHITE), bgcolor=ft.Colors.TEAL_700, padding=3, border_radius=3),
            ],
            spacing=4,
            wrap=True,
        )

        four_step_container.controls = [
            ft.Divider(height=12),
            ft.Text("4. Sunil Gondhalekar 4-Step Theory (CSL & Aspects)", size=15, weight=ft.FontWeight.BOLD, color=ft.Colors.GREEN_300 if dark else ft.Colors.GREEN_900),
            legend,
            ft.Row(step_btns, spacing=6, wrap=True),
            ft.Row(house_btns_row1, spacing=4),
            ft.Row(house_btns_row2, spacing=4),
        ]

    # --- 7. VIMSHOTTARI DASHA WITH GLOBAL PLANET HIGHLIGHT ---
    def on_dasha_node_tap(node_key, can_expand):
        dismiss_keyboard()
        lords_chain = node_key.split(">")
        clear_all_highlights()
        state["dasha_planets"] = set(lords_chain)
        state["dasha_node_key"] = node_key
        selected_info.value = f"Dasha Chain Highlighted: {'-'.join(lords_chain)} [Purple]"

        if can_expand:
            if node_key in state["expanded_nodes"]:
                to_remove = [k for k in state["expanded_nodes"] if k == node_key or k.startswith(node_key + ">")]
                for k in to_remove:
                    state["expanded_nodes"].remove(k)
            else:
                state["expanded_nodes"].add(node_key)

        render_all()
        page.update()

    def build_dasha_level_ui(periods, level_idx, parent_key, prefix_lords):
        dark = is_dark_active()
        level_names = ["Dasha", "Bhukti", "Antara", "Sookshma", "Prana"]
        level_colors = (
            [ft.Colors.INDIGO_200, ft.Colors.TEAL_200, ft.Colors.PURPLE_200, ft.Colors.AMBER_200, ft.Colors.BLUE_GREY_200]
            if dark else
            [ft.Colors.INDIGO_900, ft.Colors.TEAL_800, ft.Colors.DEEP_PURPLE_700, ft.Colors.BROWN_700, ft.Colors.BLUE_GREY_800]
        )
        widgets = []
        now_dt = state["chart_dt"]

        for p in periods:
            node_key = f"{parent_key}>{p['lord']}" if parent_key else p["lord"]
            is_expanded = node_key in state["expanded_nodes"]
            is_running = (p["start"] <= now_dt <= p["end"])
            is_selected_dasha = (state["dasha_node_key"] == node_key)
            can_expand = (level_idx < 4)

            fmt = "%d-%b-%Y" if level_idx <= 1 else ("%d-%b-%y %H:%M" if level_idx == 2 else "%d-%b %H:%M:%S")
            date_range = f"{p['start'].strftime(fmt)}  →  {p['end'].strftime(fmt)}"
            chain_label = "-".join(prefix_lords + [p["lord"]])
            icon_char = ("▼ " if is_expanded else "▶ ") if can_expand else "• "

            if is_selected_dasha:
                card_bg = ft.Colors.DEEP_PURPLE_900 if dark else ft.Colors.DEEP_PURPLE_100
                card_border = ft.Colors.PURPLE_300 if dark else ft.Colors.DEEP_PURPLE_600
            elif is_running:
                card_bg = "#332B00" if dark else ft.Colors.YELLOW_100
                card_border = ft.Colors.AMBER_600 if dark else ft.Colors.AMBER_400
            else:
                card_bg = ("#181818" if level_idx == 0 else "#101010") if dark else (ft.Colors.GREY_100 if level_idx == 0 else ft.Colors.WHITE)
                card_border = ft.Colors.GREY_800 if dark else ft.Colors.GREY_300

            row_card = ft.Container(
                content=ft.Row(
                    [
                        ft.Text(f"{icon_char}{chain_label} ({level_names[level_idx][0]})", size=12, weight=ft.FontWeight.BOLD, color=level_colors[level_idx]),
                        ft.Text(date_range, size=11, color=ft.Colors.WHITE70 if dark else ft.Colors.BLACK87),
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                ),
                bgcolor=card_bg,
                border=ft.border.all(1, card_border),
                border_radius=5,
                padding=ft.padding.symmetric(horizontal=8, vertical=6),
                margin=ft.margin.only(left=level_idx * 12, top=2, bottom=2),
                on_click=lambda e, nk=node_key, ce=can_expand: on_dasha_node_tap(nk, ce),
            )
            widgets.append(row_card)

            if is_expanded and can_expand:
                sub_periods = generate_sub_periods(p["start"], p["days"], p["lord_idx"])
                widgets.extend(build_dasha_level_ui(sub_periods, level_idx + 1, node_key, prefix_lords + [p["lord"]]))

        return widgets

    def render_vimshottari():
        if not state["mahadashas"]:
            return
        dark = is_dark_active()
        tree_controls = build_dasha_level_ui(state["mahadashas"], 0, "", [])
        vimshottari_container.controls = [
            ft.Divider(height=15),
            ft.Text("5. Vimshottari Dasha (Tap Period to Highlight & Expand)", size=15, weight=ft.FontWeight.BOLD, color=ft.Colors.PURPLE_200 if dark else ft.Colors.DEEP_PURPLE_800),
            ft.Text("Levels: Dasha (D) > Bhukti (B) > Antara (A) > Sookshma (S) > Prana (P)", size=11, color=ft.Colors.GREY_400 if dark else ft.Colors.GREY_700),
            ft.Column(tree_controls, spacing=2),
        ]

    # --- 5. FREEZE FIRST COLUMN HELPER ---
    def build_frozen_table(headers, widths, data_rows, row_border_color, dark):
        frozen_col = [make_cell(headers[0], True, widths[0])]
        scroll_rows = [ft.Row([make_cell(h, True, w) for h, w in zip(headers[1:], widths[1:])], spacing=2)]

        for row in data_rows:
            frozen_col.append(
                ft.Container(
                    content=make_cell(row[0], False, widths[0]),
                    border=ft.border.only(bottom=ft.BorderSide(1, row_border_color))
                )
            )
            scroll_rows.append(
                ft.Container(
                    content=ft.Row([make_cell(val, False, w) for val, w in zip(row[1:], widths[1:])], spacing=2),
                    border=ft.border.only(bottom=ft.BorderSide(1, row_border_color))
                )
            )

        frozen_container = ft.Container(
            content=ft.Column(frozen_col, spacing=0),
            border=ft.border.only(right=ft.BorderSide(1.5, ft.Colors.INDIGO_400 if dark else ft.Colors.INDIGO_200)),
            padding=ft.padding.only(right=2),
        )
        scrollable_part = ft.Row([ft.Column(scroll_rows, spacing=0)], scroll=ft.ScrollMode.ALWAYS, expand=True)
        return ft.Row([frozen_container, scrollable_part], spacing=2, vertical_alignment=ft.CrossAxisAlignment.START)

    def render_tables():
        if not state["houses_data"] or not state["planets_data"]:
            return
        dark = is_dark_active()
        row_border_color = ft.Colors.GREY_800 if dark else ft.Colors.GREY_300

        rp_title = "1. Horary Ruling Planets (RP)" if state["is_horary"] else "1. Ruling Planets (RP)"
        rp_headers = ["Factor", "SGL", "STL", "SBL", "SSL"]
        rp_widths = [105, 42, 42, 42, 42]
        rp_table = build_frozen_table(rp_headers, rp_widths, state["rp_data"], row_border_color, dark)
        rp_table_container.controls = [
            ft.Text(rp_title, size=15, weight=ft.FontWeight.BOLD, color=ft.Colors.TEAL_200 if dark else ft.Colors.TEAL_800),
            rp_table,
            ft.Divider(height=10, color=ft.Colors.TRANSPARENT),
        ]

        h_title = "2. Horary Placidus Houses" if state["is_horary"] else "2. Placidus Houses (Frozen House Column)"
        h_headers = ["House", "Sign", "Degree", "SGL", "STL", "SBL", "SSL", "SSSL"]
        h_widths = [48, 42, 74, 38, 38, 38, 38, 38]
        h_table = build_frozen_table(h_headers, h_widths, state["houses_data"], row_border_color, dark)
        houses_table_container.controls = [
            ft.Text(h_title, size=15, weight=ft.FontWeight.BOLD, color=ft.Colors.INDIGO_200 if dark else ft.Colors.INDIGO_800),
            h_table,
        ]

        p_headers = ["Planet", "Occ", "Position", "Sign", "PS", "Own(U)", "Own(T)", "SGL", "STL", "SBL", "SSL", "SSSL"]
        p_widths = [54, 42, 74, 42, 42, 68, 68, 38, 38, 38, 38, 38]
        p_table = build_frozen_table(p_headers, p_widths, state["planets_data"], row_border_color, dark)
        planets_table_container.controls = [
            ft.Divider(height=12, color=ft.Colors.TRANSPARENT),
            ft.Text("3. Planets Positions (Frozen Planet Column)", size=15, weight=ft.FontWeight.BOLD, color=ft.Colors.INDIGO_200 if dark else ft.Colors.INDIGO_800),
            p_table,
        ]

    def render_all():
        render_tables()
        render_4step_panel()
        render_vimshottari()

    def calculate_chart(e):
        dismiss_keyboard()
        try:
            horary_raw = horary_input.value.strip()
            horary_val = None
            if horary_raw != "":
                if not horary_raw.isdigit() or not (1 <= int(horary_raw) <= 249):
                    status_text.value = "Error: Horary Number must be between 1 and 249!"
                    page.update()
                    return
                horary_val = int(horary_raw)

            loading_ring.visible = True
            status_text.value = "Connecting to Swiss Ephemeris Server... (Wait 20s if waking up)"
            page.update()

            lat = float(lat_input.value.strip())
            lon = float(lon_input.value.strip())
            date_str = selected_date_state["date"]
            time_str = f"{hour_dropdown.value}:{min_dropdown.value}:{sec_dropdown.value}"
            dt_ist = datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M:%S")

            payload = json.dumps({
                "lat": lat,
                "lon": lon,
                "date": date_str,
                "time": time_str,
                "ayanamsa_type": ayanamsa_dropdown.value,
                "node_type": node_dropdown.value,
                "use_geocentric": geocentric_switch.value,
                "horary_num": horary_val,
            }).encode("utf-8")

            req = urllib.request.Request(
                API_URL,
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST"
            )

            with urllib.request.urlopen(req, timeout=45) as resp:
                data = json.loads(resp.read().decode("utf-8"))

            state["is_horary"] = data.get("is_horary", False)
            state["rp_data"] = data["rp_data"]
            state["houses_data"] = data["houses_data"]
            state["planets_data"] = data["planets_data"]
            state["planets_deg"] = data["planets_deg"]
            state["planets_lords"] = data["planets_lords"]
            state["cusps_lords"] = data["cusps_lords"]
            state["mahadashas"] = get_mahadashas(data["moon_deg"], dt_ist)
            state["chart_dt"] = dt_ist
            state["expanded_nodes"] = set()
            clear_all_highlights()

            if state["is_horary"]:
                horary_banner.content.value = f"KP HORARY MODE ACTIVE — Number #{horary_val}"
                horary_banner.visible = True
            else:
                horary_banner.visible = False

            ayanamsa = data["ayanamsa"]
            ayan_d = int(ayanamsa)
            ayan_m = int((ayanamsa - ayan_d) * 60)
            ayan_s = round((((ayanamsa - ayan_d) * 60) - ayan_m) * 60, 2)
            mode_tag = f"Horary #{horary_val}" if state["is_horary"] else "Natal/Transit"
            status_text.value = f"[{mode_tag}] Ayanamsa: {ayan_d:02d}°{ayan_m:02d}'{ayan_s:05.2f}\" | {date_str} {time_str}"
            selected_info.value = "Data Loaded! Tap any cell, Dasha period, or 4-Step Theory."

            render_all()
        except Exception as ex:
            status_text.value = f"Error: {str(ex)}"
        finally:
            loading_ring.visible = False
            page.update()

    go_btn = ft.ElevatedButton(
        text="Go to Houses and Planets",
        icon=ft.Icons.CLOUD_SYNC,
        bgcolor=ft.Colors.INDIGO_700,
        color=ft.Colors.WHITE,
        on_click=calculate_chart,
        width=260,
        height=45
    )

    apply_theme_colors()

    main_scroll_view = ft.Column(
        [
            dummy_focus,
            app_title,
            ft.Container(content=theme_selector, alignment=ft.alignment.center, padding=ft.padding.only(bottom=4)),
            city_dropdown,
            ft.Row([location_search_input, search_loc_btn], spacing=6),
            ft.Row([lat_input, lon_input], spacing=8),
            ft.Row([date_btn], spacing=8),
            ft.Row([hour_dropdown, min_dropdown, sec_dropdown], spacing=6),
            ft.Row([ayanamsa_dropdown, node_dropdown], spacing=8),
            ft.Row([horary_input, clear_horary_btn, geocentric_switch], spacing=6),
            ft.Row([go_btn, loading_ring], alignment=ft.MainAxisAlignment.CENTER, spacing=10),
            horary_banner,
            status_text,
            selected_info,
            ft.Divider(),
            rp_table_container,
            houses_table_container,
            planets_table_container,
            four_step_container,
            vimshottari_container,
        ],
        scroll=ft.ScrollMode.AUTO,
        expand=True,
    )

    page.add(
        ft.SafeArea(
            content=ft.GestureDetector(
                content=main_scroll_view,
                on_tap=dismiss_keyboard,
            ),
            expand=True,
        )
    )

ft.app(target=main)
