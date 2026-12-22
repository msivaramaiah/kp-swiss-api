import flet as ft
import os
import json
import urllib.request
from datetime import datetime, timedelta

# మీ Render API లింక్ ఇక్కడ ఇవ్వండి (చివర /calculate ఉండాలి):
API_URL = "https://kp-swiss-api.onrender.com/"

DASHA_LORDS = ["Ke", "Ve", "Su", "Mo", "Ma", "Ra", "Ju", "Sa", "Me"]
DASHA_YEARS = [7, 20, 6, 10, 7, 18, 16, 19, 17]

CITIES = {
    "Mumbai (NSE)": ("19.0549", "72.8692"),
    "Vijayawada": ("16.5062", "80.6480"),
    "Hyderabad": ("17.3850", "78.4867"),
    "New Delhi": ("28.6139", "77.2090"),
    "Custom": ("", ""),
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
    page.padding = 10
    page.scroll = ft.ScrollMode.AUTO

    def is_dark_active():
        if page.theme_mode == ft.ThemeMode.DARK:
            return True
        if page.theme_mode == ft.ThemeMode.LIGHT:
            return False
        return page.platform_brightness == ft.Brightness.DARK

    app_title = ft.Text("KP Astrology Pro (Swiss Ephemeris)", size=17, weight=ft.FontWeight.BOLD)
    status_text = ft.Text("Ready (Connects to GitHub Swiss Ephemeris Server)", size=12, weight=ft.FontWeight.W_500)
    selected_info = ft.Text("Tap any Planet/House to highlight, or use 4-Step Theory below.", size=12, italic=True)
    loading_ring = ft.ProgressRing(width=20, height=20, stroke_width=2, visible=False)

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

    today_str = datetime.now().strftime("%Y-%m-%d")
    lat_input = ft.TextField(label="Latitude", value="19.0549", expand=True, dense=True)
    lon_input = ft.TextField(label="Longitude", value="72.8692", expand=True, dense=True)

    def on_city_change(e):
        selected = city_dropdown.value
        if selected in CITIES and selected != "Custom":
            lat_val, lon_val = CITIES[selected]
            lat_input.value = lat_val
            lon_input.value = lon_val
            page.update()

    def on_manual_coord_change(e):
        city_dropdown.value = "Custom"
        page.update()

    lat_input.on_change = on_manual_coord_change
    lon_input.on_change = on_manual_coord_change

    city_dropdown = ft.Dropdown(
        label="Select City",
        value="Mumbai (NSE)",
        options=[ft.dropdown.Option(city) for city in CITIES.keys()],
        on_change=on_city_change,
        dense=True,
    )

    ayanamsa_dropdown = ft.Dropdown(
        label="Ayanamsa",
        value="KP_NEW",
        options=[
            ft.dropdown.Option("KP_NEW", "KP New (VP291)"),
            ft.dropdown.Option("KP_OLD", "KP Old (Original)"),
        ],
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
        expand=True,
        dense=True,
    )

    date_input = ft.TextField(label="Date (YYYY-MM-DD)", value=today_str, expand=True, dense=True)
    time_input = ft.TextField(label="Time (HH:MM:SS IST)", value="09:15:00", expand=True, dense=True)

    state = {
        "highlight": None,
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
    }

    rp_table_container = ft.Column()
    houses_table_container = ft.Column()
    planets_table_container = ft.Column()
    four_step_container = ft.Column()
    vimshottari_container = ft.Column()

    def normalize_token(text):
        return text.replace(" (R)", "").strip()

    def on_word_tap(raw_word):
        token = normalize_token(raw_word)
        if not token or token == "-":
            return
        state["step_primary"] = None
        state["step_aspects"] = {}
        state["selected_step"] = None
        state["selected_house"] = None

        if state["highlight"] == token:
            state["highlight"] = None
            selected_info.value = "Highlight cleared."
        else:
            state["highlight"] = token
            selected_info.value = f"Highlighted: {token} (Tap again to clear)"
        render_all()
        page.update()

    def make_cell(text, is_header=False, width=None):
        dark = is_dark_active()
        token = normalize_token(text)
        tokens_in_cell = [t.strip() for t in token.split(",")]

        is_word_hl = (not is_header) and (state["highlight"] is not None) and (state["highlight"] in tokens_in_cell)
        is_step_pri = (not is_header) and (state["step_primary"] is not None) and (token == state["step_primary"])
        is_step_asp = (not is_header) and (token in state["step_aspects"])

        if is_step_pri:
            bg_color = ft.Colors.GREEN_600 if dark else ft.Colors.GREEN_400
            txt_color = ft.Colors.WHITE
        elif is_step_asp:
            bg_color = ft.Colors.BLUE_800 if dark else ft.Colors.LIGHT_BLUE_200
            txt_color = ft.Colors.WHITE if dark else ft.Colors.INDIGO_900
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

        weight = ft.FontWeight.BOLD if (is_header or is_word_hl or is_step_pri or is_step_asp or text == "True" or token.startswith("H") or len(token) == 2) else ft.FontWeight.NORMAL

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
        state["step_primary"] = target
        state["step_aspects"] = aspects

        asp_str = ", ".join([f"{p} ({a})" for p, a in aspects.items()]) if aspects else "None"
        selected_info.value = f"{desc} [Green] | Aspects: {asp_str} [Blue]"

    def on_step_click(step_num):
        state["selected_step"] = step_num
        if state["selected_house"] is None:
            state["selected_house"] = 1
        apply_4step_highlight()
        render_all()
        page.update()

    def on_house_btn_click(h_num):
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

        four_step_container.controls = [
            ft.Divider(height=12),
            ft.Text("4. Sunil Gondhalekar 4-Step Theory (CSL & Aspects)", size=15, weight=ft.FontWeight.BOLD, color=ft.Colors.GREEN_300 if dark else ft.Colors.GREEN_900),
            ft.Text("Select Step (1-4) & House (1-12) to highlight CSL step planet & Conj/Opp/Trin/Squ/Sext:", size=11, color=ft.Colors.GREY_400 if dark else ft.Colors.GREY_700),
            ft.Row(step_btns, spacing=6, wrap=True),
            ft.Row(house_btns_row1, spacing=4),
            ft.Row(house_btns_row2, spacing=4),
        ]

    def toggle_dasha_node(node_key):
        if node_key in state["expanded_nodes"]:
            to_remove = [k for k in state["expanded_nodes"] if k == node_key or k.startswith(node_key + ">")]
            for k in to_remove:
                state["expanded_nodes"].remove(k)
        else:
            state["expanded_nodes"].add(node_key)
        render_vimshottari()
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
            can_expand = (level_idx < 4)

            fmt = "%d-%b-%Y" if level_idx <= 1 else ("%d-%b-%y %H:%M" if level_idx == 2 else "%d-%b %H:%M:%S")
            date_range = f"{p['start'].strftime(fmt)}  →  {p['end'].strftime(fmt)}"
            chain_label = "-".join(prefix_lords + [p["lord"]])
            icon_char = ("▼ " if is_expanded else "▶ ") if can_expand else "• "

            if is_running:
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
                on_click=(lambda e, nk=node_key: toggle_dasha_node(nk)) if can_expand else None,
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
            ft.Text("5. Vimshottari Dasha (Tap to Expand/Collapse DBASP)", size=15, weight=ft.FontWeight.BOLD, color=ft.Colors.PURPLE_200 if dark else ft.Colors.DEEP_PURPLE_800),
            ft.Text("Levels: Dasha (D) > Bhukti (B) > Antara (A) > Sookshma (S) > Prana (P)", size=11, color=ft.Colors.GREY_400 if dark else ft.Colors.GREY_700),
            ft.Column(tree_controls, spacing=2),
        ]

    def render_tables():
        if not state["houses_data"] or not state["planets_data"]:
            return
        dark = is_dark_active()
        row_border_color = ft.Colors.GREY_800 if dark else ft.Colors.GREY_300

        rp_headers = ["Factor", "SGL", "STL", "SBL", "SSL"]
        rp_widths = [85, 42, 42, 42, 42]
        rp_rows = [ft.Row([make_cell(h, True, w) for h, w in zip(rp_headers, rp_widths)], spacing=2)]
        for row in state["rp_data"]:
            rp_rows.append(
                ft.Container(
                    content=ft.Row([make_cell(val, False, w) for val, w in zip(row, rp_widths)], spacing=2),
                    border=ft.border.only(bottom=ft.BorderSide(1, row_border_color))
                )
            )
        rp_table_container.controls = [
            ft.Text("1. Ruling Planets (RP)", size=15, weight=ft.FontWeight.BOLD, color=ft.Colors.TEAL_200 if dark else ft.Colors.TEAL_800),
            ft.Row([ft.Column(rp_rows, spacing=0)], scroll=ft.ScrollMode.ALWAYS),
            ft.Divider(height=10, color=ft.Colors.TRANSPARENT),
        ]

        h_headers = ["House", "Sign", "Degree", "SGL", "STL", "SBL", "SSL", "SSSL"]
        h_widths = [48, 42, 74, 38, 38, 38, 38, 38]
        h_rows = [ft.Row([make_cell(h, True, w) for h, w in zip(h_headers, h_widths)], spacing=2)]
        for row in state["houses_data"]:
            h_rows.append(
                ft.Container(
                    content=ft.Row([make_cell(val, False, w) for val, w in zip(row, h_widths)], spacing=2),
                    border=ft.border.only(bottom=ft.BorderSide(1, row_border_color))
                )
            )
        houses_table_container.controls = [
            ft.Text("2. Placidus Houses (Swiss Ephemeris)", size=15, weight=ft.FontWeight.BOLD, color=ft.Colors.INDIGO_200 if dark else ft.Colors.INDIGO_800),
            ft.Row([ft.Column(h_rows, spacing=0)], scroll=ft.ScrollMode.ALWAYS),
        ]

        p_headers = ["Planet", "Occ", "Position", "Sign", "PS", "Own(U)", "Own(T)", "SGL", "STL", "SBL", "SSL", "SSSL"]
        p_widths = [54, 42, 74, 42, 42, 68, 68, 38, 38, 38, 38, 38]
        p_rows = [ft.Row([make_cell(h, True, w) for h, w in zip(p_headers, p_widths)], spacing=2)]
        for row in state["planets_data"]:
            p_rows.append(
                ft.Container(
                    content=ft.Row([make_cell(val, False, w) for val, w in zip(row, p_widths)], spacing=2),
                    border=ft.border.only(bottom=ft.BorderSide(1, row_border_color))
                )
            )
        planets_table_container.controls = [
            ft.Divider(height=12, color=ft.Colors.TRANSPARENT),
            ft.Text("3. Planets Positions (Swiss Ephemeris)", size=15, weight=ft.FontWeight.BOLD, color=ft.Colors.INDIGO_200 if dark else ft.Colors.INDIGO_800),
            ft.Row([ft.Column(p_rows, spacing=0)], scroll=ft.ScrollMode.ALWAYS),
        ]

    def render_all():
        render_tables()
        render_4step_panel()
        render_vimshottari()

    def calculate_chart(e):
        try:
            loading_ring.visible = True
            status_text.value = "Connecting to GitHub Swiss Ephemeris Server... (Wait 20s if waking up)"
            page.update()

            lat = float(lat_input.value.strip())
            lon = float(lon_input.value.strip())
            date_str = date_input.value.strip()
            time_str = time_input.value.strip()
            dt_ist = datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M:%S")

            payload = json.dumps({
                "lat": lat,
                "lon": lon,
                "date": date_str,
                "time": time_str,
                "ayanamsa_type": ayanamsa_dropdown.value,
                "node_type": node_dropdown.value
            }).encode("utf-8")

            req = urllib.request.Request(
                API_URL,
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST"
            )

            with urllib.request.urlopen(req, timeout=45) as resp:
                data = json.loads(resp.read().decode("utf-8"))

            state["rp_data"] = data["rp_data"]
            state["houses_data"] = data["houses_data"]
            state["planets_data"] = data["planets_data"]
            state["planets_deg"] = data["planets_deg"]
            state["planets_lords"] = data["planets_lords"]
            state["cusps_lords"] = data["cusps_lords"]
            state["mahadashas"] = get_mahadashas(data["moon_deg"], dt_ist)
            state["chart_dt"] = dt_ist
            state["expanded_nodes"] = set()
            state["highlight"] = None
            state["step_primary"] = None
            state["step_aspects"] = {}
            state["selected_step"] = None
            state["selected_house"] = None

            ayanamsa = data["ayanamsa"]
            ayan_d = int(ayanamsa)
            ayan_m = int((ayanamsa - ayan_d) * 60)
            ayan_s = int(round((((ayanamsa - ayan_d) * 60) - ayan_m) * 60))
            status_text.value = f"Swiss Ephemeris KP Ayanamsa: {ayan_d:02d}°{ayan_m:02d}'{ayan_s:02d}\" | {city_dropdown.value}"
            selected_info.value = "100% Swiss Ephemeris Data Loaded! Tap any word to highlight."

            render_all()
        except Exception as ex:
            status_text.value = f"Connection/Input Error: {str(ex)}"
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

    page.add(
        app_title,
        ft.Container(content=theme_selector, alignment=ft.alignment.center, padding=ft.padding.only(bottom=4)),
        city_dropdown,
        ft.Row([lat_input, lon_input], spacing=8),
        ft.Row([date_input, time_input], spacing=8),
        ft.Row([ayanamsa_dropdown, node_dropdown], spacing=8),
        ft.Row([go_btn, loading_ring], alignment=ft.MainAxisAlignment.CENTER, spacing=10),
        status_text,
        selected_info,
        ft.Divider(),
        rp_table_container,
        houses_table_container,
        planets_table_container,
        four_step_container,
        vimshottari_container,
    )

port = int(os.environ.get("PORT", 8550))
ft.app(target=main, view=ft.AppView.WEB_BROWSER, host="0.0.0.0", port=port)
