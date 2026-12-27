import flet as ft
import os
import json
import gzip
import re
import threading
import time
import urllib.request
import urllib.parse
from datetime import datetime, timedelta

BASE_API = "https://kp-swiss-api.onrender.com"
API_URL = f"{BASE_API}/calculate"
TIMELINE_API_URL = f"{BASE_API}/csl_timeline"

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

def generate_sub_periods(start_dt, duration_days, start_lord_idx):
    periods = []
    curr_dt = start_dt
    for i in range(9):
        idx = (start_lord_idx + i) % 9
        lord = DASHA_LORDS[idx]
        sub_days = duration_days * (DASHA_YEARS[idx] / 120.0)
        end_dt = curr_dt + timedelta(days=sub_days)
        periods.append({"lord": lord, "lord_idx": idx, "start": curr_dt, "end": end_dt, "days": sub_days})
        curr_dt = end_dt
    return periods

def get_mahadashas(moon_deg, birth_dt):
    total_mins = norm360(moon_deg) * 60.0
    nak_idx = int(total_mins // 800.0)
    start_lord_idx = nak_idx % 9
    rem_nak = total_mins % 800.0
    passed_fraction = rem_nak / 800.0
    days_per_year = 365.2425
    elapsed_days = passed_fraction * DASHA_YEARS[start_lord_idx] * days_per_year
    curr_start = birth_dt - timedelta(days=elapsed_days)
    mahadashas = []
    for i in range(9):
        idx = (start_lord_idx + i) % 9
        lord = DASHA_LORDS[idx]
        dur_days = DASHA_YEARS[idx] * days_per_year
        end_dt = curr_start + timedelta(days=dur_days)
        mahadashas.append({"lord": lord, "lord_idx": idx, "start": curr_start, "end": end_dt, "days": dur_days})
        curr_start = end_dt
    return mahadashas

def get_western_aspects(target_planet, planets_deg_dict, orb=3.5):
    if not planets_deg_dict or target_planet not in planets_deg_dict:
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

def get_save_dir():
    base = os.environ.get("FLET_APP_STORAGE_DATA") or os.path.expanduser("~")
    save_dir = os.path.join(base, "kp_saved_charts")
    os.makedirs(save_dir, exist_ok=True)
    return save_dir

def main(page: ft.Page):
    page.title = "KP Astrology Pro (Swiss Ephemeris)"
    page.theme_mode = ft.ThemeMode.SYSTEM
    page.padding = 8

    def open_overlay(ctrl):
        try:
            page.open(ctrl)
        except Exception:
            if isinstance(ctrl, ft.AlertDialog):
                page.dialog = ctrl
                ctrl.open = True
            elif hasattr(ctrl, "pick_files"):
                pass
            else:
                ctrl.open = True
            page.update()

    def close_overlay(ctrl):
        try:
            page.close(ctrl)
        except Exception:
            ctrl.open = False
            page.update()

    def is_dark_active():
        if page.theme_mode == ft.ThemeMode.DARK:
            return True
        if page.theme_mode == ft.ThemeMode.LIGHT:
            return False
        return page.platform_brightness == ft.Brightness.DARK

    app_title = ft.Text("KP Astrology Pro (Swiss Ephemeris)", size=17, weight=ft.FontWeight.BOLD)
    status_text = ft.Text("Ready (RVA NKPA, Horary 1-249 & Offline Save)", size=12, weight=ft.FontWeight.W_500)
    selected_info = ft.Text("Underlined Bold = Positional Status (PS) | Tap any cell to highlight.", size=12, italic=True)
    loading_ring = ft.ProgressRing(width=20, height=20, stroke_width=2, visible=False)
    dummy_focus = ft.TextField(width=1, height=1, opacity=0, read_only=True)

    # Large Centered Half-Screen Drop Animation Box (0.1s)
    anim_toast_text = ft.Text("", size=20, weight=ft.FontWeight.BOLD, color=ft.Colors.WHITE, text_align=ft.TextAlign.CENTER)
    anim_toast = ft.Container(
        content=ft.Container(
            content=ft.Column([
                ft.Icon(ft.Icons.ARROW_DOWNWARD_ROUNDED, color=ft.Colors.AMBER_300, size=48),
                anim_toast_text,
                ft.Text("Added to Bottom Log", size=13, color=ft.Colors.CYAN_200, italic=True),
            ], alignment=ft.MainAxisAlignment.CENTER, horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=8),
            width=280,
            height=220,
            bgcolor=ft.Colors.INDIGO_900,
            padding=20,
            border_radius=24,
            border=ft.border.all(2.5, ft.Colors.AMBER_400),
            shadow=ft.BoxShadow(blur_radius=25, color=ft.Colors.BLACK87),
        ),
        alignment=ft.alignment.center,
        expand=True,
        opacity=0.0,
        scale=0.85,
        animate_opacity=ft.Animation(80, ft.AnimationCurve.EASE_OUT),
        animate_scale=ft.Animation(80, ft.AnimationCurve.EASE_OUT),
        visible=False,
    )

    toast_timer = {"t": None}

    def trigger_drop_animation(label_msg):
        if toast_timer["t"]:
            toast_timer["t"].cancel()
        anim_toast_text.value = f"{label_msg} ↓"
        anim_toast.visible = True
        anim_toast.opacity = 1.0
        anim_toast.scale = 1.0
        page.update()

        def hide_toast():
            try:
                anim_toast.opacity = 0.0
                anim_toast.scale = 0.85
                page.update()
                time.sleep(0.06)
                anim_toast.visible = False
                page.update()
            except Exception:
                pass

        t = threading.Timer(0.1, hide_toast)
        toast_timer["t"] = t
        t.start()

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
        page.theme_mode = ft.ThemeMode.SYSTEM if val == "system" else (ft.ThemeMode.LIGHT if val == "light" else ft.ThemeMode.DARK)
        apply_theme_colors()
        render_all()
        page.update()

    page.on_platform_brightness_change = lambda e: (apply_theme_colors(), render_all(), page.update()) if page.theme_mode == ft.ThemeMode.SYSTEM else None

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

    lat_input = ft.TextField(label="Latitude", value="19.0549", expand=True, dense=True)
    lon_input = ft.TextField(label="Longitude", value="72.8692", expand=True, dense=True)
    location_search_input = ft.TextField(label="Search City or Paste Google Maps Link / Coords", hint_text="e.g. Vijayawada or 16.5062, 80.6480", expand=True, dense=True)

    # Separate Timeline Inputs (Default equal to Main Inputs)
    tl_lat_input = ft.TextField(label="Timeline Lat", value="19.0549", expand=True, dense=True)
    tl_lon_input = ft.TextField(label="Timeline Lon", value="72.8692", expand=True, dense=True)
    tl_edited = {"flag": False}

    def sync_to_timeline(force=False):
        if force or not tl_edited["flag"]:
            tl_lat_input.value = lat_input.value
            tl_lon_input.value = lon_input.value
            tl_date_state["date"] = selected_date_state["date"]
            tl_date_btn.text = f"TL Date: {tl_date_state['date']}"
            tl_hour_dropdown.value = hour_dropdown.value
            tl_min_dropdown.value = min_dropdown.value
            tl_sec_dropdown.value = sec_dropdown.value
            if force:
                tl_edited["flag"] = False

    def mark_tl_edited(e=None):
        tl_edited["flag"] = True

    tl_lat_input.on_change = mark_tl_edited
    tl_lon_input.on_change = mark_tl_edited

    def on_city_change(e):
        dismiss_keyboard()
        if city_dropdown.value in CITIES and city_dropdown.value != "Custom / Searched":
            lat_input.value, lon_input.value = CITIES[city_dropdown.value]
            sync_to_timeline()
            page.update()

    def on_main_latlon_change(e):
        city_dropdown.value = "Custom / Searched"
        sync_to_timeline()
        page.update()

    lat_input.on_change = on_main_latlon_change
    lon_input.on_change = on_main_latlon_change

    def search_or_parse_location(e):
        dismiss_keyboard()
        query = location_search_input.value.strip()
        if not query:
            return
        coord_match = re.search(r'(@|q=|ll=|place/[^/]+/@)?(-?\d{1,2}\.\d+)[,\s]+(-?\d{1,3}\.\d+)', query)
        if coord_match:
            lat_input.value = str(round(float(coord_match.group(2)), 6))
            lon_input.value = str(round(float(coord_match.group(3)), 6))
            city_dropdown.value = "Custom / Searched"
            sync_to_timeline()
            status_text.value = f"Extracted: {lat_input.value}, {lon_input.value}"
            page.update()
            return
        if "goo.gl" in query or "maps.app" in query or query.startswith("http"):
            try:
                req = urllib.request.Request(query, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=10) as resp:
                    final_url = resp.geturl()
                m = re.search(r'(@|q=|ll=|3d)(-?\d{1,2}\.\d+)(?:,|!4d)(-?\d{1,3}\.\d+)', final_url)
                if m:
                    lat_input.value = str(round(float(m.group(2)), 6))
                    lon_input.value = str(round(float(m.group(3)), 6))
                    city_dropdown.value = "Custom / Searched"
                    sync_to_timeline()
                    status_text.value = f"Maps Pin: {lat_input.value}, {lon_input.value}"
                    page.update()
                    return
            except Exception as ex:
                status_text.value = f"Map Link Error: {str(ex)}"
                page.update()
                return
        try:
            geo_url = "https://openstreetmap.org" + f"{urllib.parse.quote(query)}&format=json&limit=1"
            req = urllib.request.Request(geo_url, headers={"User-Agent": "KPAstrologyProApp/1.0"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                results = json.loads(resp.read().decode("utf-8"))
            if results:
                lat_input.value = str(round(float(results[0]["lat"]), 4))
                lon_input.value = str(round(float(results[0]["lon"]), 4))
                city_dropdown.value = "Custom / Searched"
                sync_to_timeline()
                status_text.value = f"Found: {results[0].get('display_name', query).split(',')[0]} ({lat_input.value}, {lon_input.value})"
            else:
                status_text.value = f"Location '{query}' not found."
        except Exception as ex:
            status_text.value = f"Search Error: {str(ex)}"
        page.update()


    search_loc_btn = ft.IconButton(icon=ft.Icons.SEARCH, bgcolor=ft.Colors.INDIGO_700, icon_color=ft.Colors.WHITE, on_click=search_or_parse_location)
    city_dropdown = ft.Dropdown(label="Quick Preset Cities", value="Mumbai (NSE)", options=[ft.dropdown.Option(c) for c in CITIES.keys()], on_change=on_city_change, dense=True)

    now_init = datetime.now()
    selected_date_state = {"date": now_init.strftime("%Y-%m-%d")}
    tl_date_state = {"date": now_init.strftime("%Y-%m-%d")}

    date_btn = ft.ElevatedButton(text=f"Date: {selected_date_state['date']}", icon=ft.Icons.CALENDAR_MONTH, on_click=lambda e: open_overlay(date_picker), expand=True)
    tl_date_btn = ft.ElevatedButton(text=f"TL Date: {tl_date_state['date']}", icon=ft.Icons.CALENDAR_MONTH, on_click=lambda e: open_overlay(tl_date_picker), expand=True)

    def on_date_picked(e):
        if date_picker.value:
            selected_date_state["date"] = date_picker.value.strftime("%Y-%m-%d")
            date_btn.text = f"Date: {selected_date_state['date']}"
            sync_to_timeline()
            page.update()

    def on_tl_date_picked(e):
        if tl_date_picker.value:
            tl_edited["flag"] = True
            tl_date_state["date"] = tl_date_picker.value.strftime("%Y-%m-%d")
            tl_date_btn.text = f"TL Date: {tl_date_state['date']}"
            page.update()

    date_picker = ft.DatePicker(first_date=datetime(1900, 1, 1), last_date=datetime(2100, 12, 31), value=now_init, on_change=on_date_picked)
    tl_date_picker = ft.DatePicker(first_date=datetime(1900, 1, 1), last_date=datetime(2100, 12, 31), value=now_init, on_change=on_tl_date_picked)
    page.overlay.extend([date_picker, tl_date_picker])

    def on_main_time_change(e):
        dismiss_keyboard()
        sync_to_timeline()
        page.update()

    def on_tl_time_change(e):
        dismiss_keyboard()
        tl_edited["flag"] = True

    hour_dropdown = ft.Dropdown(label="Hour", value="09", options=[ft.dropdown.Option(f"{h:02d}") for h in range(24)], on_change=on_main_time_change, expand=True, dense=True)
    min_dropdown = ft.Dropdown(label="Min", value="15", options=[ft.dropdown.Option(f"{m:02d}") for m in range(60)], on_change=on_main_time_change, expand=True, dense=True)
    sec_dropdown = ft.Dropdown(label="Sec", value="00", options=[ft.dropdown.Option(f"{s:02d}") for s in range(60)], on_change=on_main_time_change, expand=True, dense=True)

    tl_hour_dropdown = ft.Dropdown(label="TL Hour", value="09", options=[ft.dropdown.Option(f"{h:02d}") for h in range(24)], on_change=on_tl_time_change, expand=True, dense=True)
    tl_min_dropdown = ft.Dropdown(label="TL Min", value="15", options=[ft.dropdown.Option(f"{m:02d}") for m in range(60)], on_change=on_tl_time_change, expand=True, dense=True)
    tl_sec_dropdown = ft.Dropdown(label="TL Sec", value="00", options=[ft.dropdown.Option(f"{s:02d}") for s in range(60)], on_change=on_tl_time_change, expand=True, dense=True)

    ayanamsa_dropdown = ft.Dropdown(
        label="Ayanamsa", value="KP_NKPA",
        options=[ft.dropdown.Option("KP_NKPA", "KP New (NKPA - RVA)"), ft.dropdown.Option("KP_NEW", "KP New (VP291)"), ft.dropdown.Option("KP_OLD", "KP Old (Original)")],
        on_change=lambda e: dismiss_keyboard(), expand=True, dense=True,
    )
    node_dropdown = ft.Dropdown(
        label="Rahu/Ketu", value="MEAN",
        options=[ft.dropdown.Option("MEAN", "Mean Node"), ft.dropdown.Option("TRUE", "True Node")],
        on_change=lambda e: dismiss_keyboard(), expand=True, dense=True,
    )
    geocentric_switch = ft.Switch(label="Geocentric Lat", value=False, on_change=lambda e: dismiss_keyboard())

    horary_input = ft.TextField(label="Horary No (1-249)", hint_text="Empty = Normal", value="", keyboard_type=ft.KeyboardType.NUMBER, expand=True, dense=True)
    clear_horary_btn = ft.IconButton(icon=ft.Icons.CLEAR, tooltip="Clear Horary", on_click=lambda e: (dismiss_keyboard(), setattr(horary_input, "value", ""), page.update()))
    horary_banner = ft.Container(content=ft.Text("", size=13, weight=ft.FontWeight.BOLD, color=ft.Colors.WHITE), bgcolor=ft.Colors.TEAL_700, padding=ft.padding.symmetric(horizontal=10, vertical=6), border_radius=6, visible=False)

    state = {
        "highlight": None, "dasha_planets": set(), "dasha_node_key": None,
        "step_primary": None, "step_aspects": {}, "selected_step": None, "selected_house": None,
        "rp_data": [], "houses_data": [], "planets_data": [], "ps_planets": set(),
        "planets_deg": {}, "planets_lords": {}, "cusps_lords": [],
        "mahadashas": [], "expanded_nodes": set(), "chart_dt": datetime.now(),
        "is_horary": False, "horary_num": None, "moon_deg": 0.0, "ayanamsa": 0.0,
        "timeline_data": None, "tap_log": [],
    }
    scroll_rows_cache = {}

    rp_table_container = ft.Column()
    houses_table_container = ft.Column()
    planets_table_container = ft.Column()
    four_step_container = ft.Column()
    vimshottari_container = ft.Column()
    timeline_container = ft.Column()
    tap_log_list_col = ft.Column(spacing=4)

    PLANET_SET = {"Su", "Mo", "Ma", "Me", "Ju", "Ve", "Sa", "Ra", "Ke"}

    def normalize_token(text):
        return text.replace(" (R)", "").strip()

    def get_planet_first_section_info(p_code):
        if not state["planets_data"]:
            return None
        for row in state["planets_data"]:
            clean_name = normalize_token(row[0])
            if clean_name == p_code:
                return {
                    "planet": row[0],
                    "occ": row[1],
                    "ps": "Yes" if row[4] == "True" else "No",
                    "own_u": row[5],
                    "own_t": row[6],
                }
        return None

    def get_timeline_row_planet_info(row_idx, p_code):
        td = state["timeline_data"]
        if not td or row_idx is None or row_idx >= len(td["rows"]):
            return None
        planet_order = ["Su", "Mo", "Ma", "Ra", "Ju", "Sa", "Me", "Ke", "Ve"]
        if p_code not in planet_order:
            return None
        p_idx = planet_order.index(p_code)
        # row: [Time] + 36 house cols (12*3) + 45 planet cols (9*5: SGL, STL, SBL, Occ, Own)
        base_col = 1 + 36 + (p_idx * 5)
        row_data = td["rows"][row_idx]
        ps_list = td.get("row_ps_list", [])
        is_ps = (row_idx < len(ps_list) and p_code in ps_list[row_idx])
        return {
            "planet": p_code,
            "occ": row_data[base_col + 3],
            "ps": "Yes" if is_ps else "No",
            "own_u": row_data[base_col + 4],
            "own_t": "-",
        }

    def append_planets_to_log(source_label, primary_list, related_dict=None, tl_row_idx=None):
        added_names = []
        entries = []
        for p in primary_list:
            if p in PLANET_SET:
                info = get_timeline_row_planet_info(tl_row_idx, p) if tl_row_idx is not None else get_planet_first_section_info(p)
                if info:
                    entries.append({"tag": source_label, "is_related": False, **info})
                    added_names.append(p)
        if related_dict:
            for p, rel_desc in related_dict.items():
                if p in PLANET_SET:
                    info = get_timeline_row_planet_info(tl_row_idx, p) if tl_row_idx is not None else get_planet_first_section_info(p)
                    if info:
                        entries.append({"tag": rel_desc, "is_related": True, **info})
                        added_names.append(p)
        if entries:
            state["tap_log"].extend(entries)
            render_tap_log()
            trigger_drop_animation(", ".join(added_names))

    def render_tap_log():
        dark = is_dark_active()
        tap_log_list_col.controls = []
        if not state["tap_log"]:
            tap_log_list_col.controls.append(
                ft.Text(
                    "Tap any planet, 4-Step button, Dasha period, or Timeline cell to log its Occupied, Owned & PS here.",
                    size=11.5,
                    italic=True,
                    color=ft.Colors.BLUE_GREY_300 if dark else ft.Colors.BLUE_GREY_600,
                )
            )
            return

        main_idx = 0
        sub_idx = 0

        for item in state["tap_log"]:
            is_rel = item["is_related"]
            if not is_rel:
                main_idx += 1
                sub_idx = 0
                prefix = f"{main_idx}. [{item['tag']}]"
            else:
                sub_idx += 1
                prefix = f"{main_idx}.{sub_idx} ↳ [{item['tag']}]"

            ps_badge_color = (ft.Colors.GREEN_700 if dark else ft.Colors.GREEN_600) if item["ps"] == "Yes" else (ft.Colors.GREY_800 if dark else ft.Colors.GREY_500)
            row_bg = ("#161B22" if not is_rel else "#10141A") if dark else (ft.Colors.INDIGO_50 if not is_rel else ft.Colors.GREY_100)
            border_col = (ft.Colors.INDIGO_700 if not is_rel else ft.Colors.BLUE_GREY_800) if dark else (ft.Colors.INDIGO_200 if not is_rel else ft.Colors.GREY_300)

            own_str = f"Own(U): {item['own_u']} | Own(T): {item['own_t']}" if item["own_t"] != "-" else f"Own: {item['own_u']}"

            tap_log_list_col.controls.append(
                ft.Container(
                    content=ft.Row([
                        ft.Text(prefix, size=11.5, weight=ft.FontWeight.W_600, color=ft.Colors.CYAN_200 if dark else ft.Colors.INDIGO_900),
                        ft.Text(item["planet"], size=12.5, weight=ft.FontWeight.BOLD, color=ft.Colors.AMBER_300 if dark else ft.Colors.DEEP_ORANGE_800),
                        ft.Text(f"Occ: {item['occ']}", size=12, weight=ft.FontWeight.BOLD, color=ft.Colors.WHITE if dark else ft.Colors.BLACK),
                        ft.Text(own_str, size=11.5, color=ft.Colors.WHITE70 if dark else ft.Colors.BLACK87),
                        ft.Container(
                            content=ft.Text(f"PS: {item['ps']}", size=10.5, weight=ft.FontWeight.BOLD, color=ft.Colors.WHITE),
                            bgcolor=ps_badge_color,
                            padding=ft.padding.symmetric(horizontal=6, vertical=2),
                            border_radius=4,
                        ),
                    ], spacing=8, wrap=True, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                    bgcolor=row_bg,
                    border=ft.border.all(1, border_col),
                    border_radius=6,
                    padding=ft.padding.symmetric(horizontal=8, vertical=5),
                    margin=ft.margin.only(left=16 if is_rel else 0),
                )
            )



    def clear_all_highlights():
        state["highlight"] = None
        state["dasha_planets"] = set()
        state["dasha_node_key"] = None
        state["step_primary"] = None
        state["step_aspects"] = {}
        state["selected_step"] = None
        state["selected_house"] = None

    def on_word_tap(raw_word, tl_row_idx=None):
        dismiss_keyboard()
        token = normalize_token(raw_word)
        if not token or token == "-":
            return
        prev_hl = state["highlight"]
        clear_all_highlights()
        if prev_hl == token and tl_row_idx is None:
            selected_info.value = "Highlight cleared."
        else:
            state["highlight"] = token
            tapped_planets = [t.strip() for t in token.split(",") if t.strip() in PLANET_SET]
            if tapped_planets:
                target_p = tapped_planets[0]
                if tl_row_idx is not None and state["timeline_data"] and "row_planets_deg" in state["timeline_data"]:
                    deg_dict = state["timeline_data"]["row_planets_deg"][tl_row_idx]
                    row_time = state["timeline_data"]["rows"][tl_row_idx][0]
                    aspects = get_western_aspects(target_p, deg_dict, orb=3.5)
                    state["step_aspects"] = aspects
                    asp_str = ", ".join([f"{p} ({a})" for p, a in aspects.items()]) if aspects else "None"
                    selected_info.value = f"TL [{row_time}] {target_p} | Aspects: {asp_str}"
                    rel_map = {p: f"TL Aspect: {a}" for p, a in aspects.items()}
                    append_planets_to_log(f"TL {row_time}", tapped_planets, rel_map, tl_row_idx=tl_row_idx)
                else:
                    aspects = get_western_aspects(target_p, state["planets_deg"], orb=3.5)
                    state["step_aspects"] = aspects
                    asp_str = ", ".join([f"{p} ({a})" for p, a in aspects.items()]) if aspects else "None"
                    selected_info.value = f"Selected: {target_p} | Aspects: {asp_str}"
                    rel_map = {p: f"Aspect: {a}" for p, a in aspects.items()}
                    append_planets_to_log("Tap", tapped_planets, rel_map)
            else:
                selected_info.value = f"Highlighted: {token} (Tap again to clear)"
        render_all()
        page.update()

    def get_aspect_colors(aspect_name, dark):
        mapping = {
            "Conj": (ft.Colors.ORANGE_700 if dark else ft.Colors.ORANGE_400),
            "Opp": (ft.Colors.RED_700 if dark else ft.Colors.RED_400),
            "Trin": (ft.Colors.BLUE_700 if dark else ft.Colors.BLUE_400),
            "Squ": (ft.Colors.PURPLE_700 if dark else ft.Colors.PURPLE_400),
            "Sext": (ft.Colors.TEAL_700 if dark else ft.Colors.TEAL_400),
        }
        return mapping.get(aspect_name, ft.Colors.BLUE_800), ft.Colors.WHITE

    def make_cell(text, is_header=False, width=None, custom_ps_set=None, tl_row_idx=None, cell_height=38):
        dark = is_dark_active()
        token = normalize_token(text)
        tokens_in_cell = [t.strip() for t in token.split(",")]
        active_ps = custom_ps_set if custom_ps_set is not None else state["ps_planets"]

        is_ps_planet = (not is_header) and (token in active_ps)
        is_word_hl = (not is_header) and (state["highlight"] is not None) and (state["highlight"] in tokens_in_cell)
        is_dasha_hl = (not is_header) and bool(state["dasha_planets"]) and any(t in state["dasha_planets"] for t in tokens_in_cell)
        is_step_pri = (not is_header) and (state["step_primary"] is not None) and (token == state["step_primary"])
        is_step_asp = (not is_header) and (token in state["step_aspects"])

        if is_step_pri:
            bg_color, txt_color = (ft.Colors.GREEN_600 if dark else ft.Colors.GREEN_500), ft.Colors.WHITE
        elif is_step_asp:
            bg_color, txt_color = get_aspect_colors(state["step_aspects"][token], dark)
        elif is_dasha_hl:
            bg_color, txt_color = (ft.Colors.DEEP_PURPLE_600 if dark else ft.Colors.DEEP_PURPLE_300), (ft.Colors.WHITE if dark else ft.Colors.BLACK)
        elif is_word_hl:
            bg_color, txt_color = (ft.Colors.AMBER_600 if dark else ft.Colors.AMBER_300), ft.Colors.BLACK
        elif is_header:
            bg_color, txt_color = (ft.Colors.INDIGO_900 if dark else ft.Colors.INDIGO_100), (ft.Colors.INDIGO_100 if dark else ft.Colors.INDIGO_900)
        else:
            bg_color = ft.Colors.TRANSPARENT
            txt_color = (ft.Colors.RED_300 if dark else ft.Colors.RED_700) if "(R)" in text else ((ft.Colors.GREEN_300 if dark else ft.Colors.GREEN_800) if text == "True" else (ft.Colors.WHITE70 if dark else ft.Colors.BLACK87))

        if is_ps_planet:
            weight = ft.FontWeight.W_900
        elif is_header or is_word_hl or is_dasha_hl or is_step_pri or is_step_asp or text == "True" or token.startswith("H") or len(token) == 2:
            weight = ft.FontWeight.BOLD
        else:
            weight = ft.FontWeight.NORMAL

        # If text is long like "H11, H12 (Conj)", use slightly smaller font so it stays clean inside fixed height
        f_size = 10.5 if len(text) > 10 else 12.5

        cell_inner = ft.Container(
            content=ft.Text(text, size=f_size, weight=weight, color=txt_color, text_align=ft.TextAlign.CENTER, max_lines=2, overflow=ft.TextOverflow.ELLIPSIS),
            padding=ft.padding.only(bottom=2),
            border=ft.border.only(bottom=ft.BorderSide(2.2, txt_color if is_ps_planet else ft.Colors.TRANSPARENT)),
        )

        return ft.Container(
            content=cell_inner,
            alignment=ft.alignment.center,
            bgcolor=bg_color,
            padding=ft.padding.symmetric(horizontal=3, vertical=2),
            border_radius=4,
            width=width,
            height=cell_height,
            on_click=(lambda e, w=text, r_i=tl_row_idx: on_word_tap(w, tl_row_idx=r_i)) if not is_header else None,
        )

    def apply_4step_highlight():
        step, h_num = state["selected_step"], state["selected_house"]
        if not step or not h_num or not state["cusps_lords"]:
            return
        _, _, csl, _, _ = state["cusps_lords"][h_num - 1]
        csl_stl = state["planets_lords"][csl][1]
        csl_sbl = state["planets_lords"][csl][2]
        csl_sbl_stl = state["planets_lords"][csl_sbl][1]
        targets = {1: (csl, f"Step 1 (CSL of H{h_num}): {csl}"), 2: (csl_stl, f"Step 2 (Star of {csl}): {csl_stl}"), 3: (csl_sbl, f"Step 3 (Sub of {csl}): {csl_sbl}"), 4: (csl_sbl_stl, f"Step 4 (Star of {csl_sbl}): {csl_sbl_stl}")}
        target, desc = targets[step]
        aspects = get_western_aspects(target, state["planets_deg"], orb=3.5)
        state["highlight"], state["dasha_planets"], state["dasha_node_key"] = None, set(), None
        state["step_primary"], state["step_aspects"] = target, aspects
        asp_str = ", ".join([f"{p} ({a})" for p, a in aspects.items()]) if aspects else "None"
        selected_info.value = f"{desc} [Green] | Aspects: {asp_str}"
        rel_map = {p: f"Aspect: {a}" for p, a in aspects.items()}
        append_planets_to_log(f"H{h_num} Step {step}", [target], rel_map)

    def on_step_click(sn):
        dismiss_keyboard()
        state["selected_step"] = sn
        if state["selected_house"] is None:
            state["selected_house"] = 1
        apply_4step_highlight()
        render_all()
        page.update()

    def on_house_btn_click(hn):
        dismiss_keyboard()
        state["selected_house"] = hn
        if state["selected_step"] is None:
            state["selected_step"] = 1
        apply_4step_highlight()
        render_all()
        page.update()

    def render_4step_panel():
        if not state["houses_data"]:
            return
        dark = is_dark_active()
        step_btns = [ft.ElevatedButton(text=f"Step {s}", bgcolor=ft.Colors.GREEN_700 if state["selected_step"] == s else (ft.Colors.GREY_800 if dark else ft.Colors.BLUE_GREY_100), color=ft.Colors.WHITE if (state["selected_step"] == s or dark) else ft.Colors.BLACK87, on_click=lambda e, sn=s: on_step_click(sn), style=ft.ButtonStyle(padding=ft.padding.symmetric(horizontal=10, vertical=6))) for s in range(1, 5)]
        r1 = [ft.ElevatedButton(text=f"{h}", width=46, height=34, bgcolor=ft.Colors.INDIGO_600 if state["selected_house"] == h else (ft.Colors.GREY_900 if dark else ft.Colors.INDIGO_50), color=ft.Colors.WHITE if (state["selected_house"] == h or dark) else ft.Colors.INDIGO_900, on_click=lambda e, hn=h: on_house_btn_click(hn), style=ft.ButtonStyle(padding=0)) for h in range(1, 7)]
        r2 = [ft.ElevatedButton(text=f"{h}", width=46, height=34, bgcolor=ft.Colors.INDIGO_600 if state["selected_house"] == h else (ft.Colors.GREY_900 if dark else ft.Colors.INDIGO_50), color=ft.Colors.WHITE if (state["selected_house"] == h or dark) else ft.Colors.INDIGO_900, on_click=lambda e, hn=h: on_house_btn_click(hn), style=ft.ButtonStyle(padding=0)) for h in range(7, 13)]
        legend = ft.Row([
            ft.Container(content=ft.Text("Step", size=10, color=ft.Colors.WHITE), bgcolor=ft.Colors.GREEN_600, padding=3, border_radius=3),
            ft.Container(content=ft.Text("Conj", size=10, color=ft.Colors.WHITE), bgcolor=ft.Colors.ORANGE_700, padding=3, border_radius=3),
            ft.Container(content=ft.Text("Opp", size=10, color=ft.Colors.WHITE), bgcolor=ft.Colors.RED_700, padding=3, border_radius=3),
            ft.Container(content=ft.Text("Trin", size=10, color=ft.Colors.WHITE), bgcolor=ft.Colors.BLUE_700, padding=3, border_radius=3),
            ft.Container(content=ft.Text("Squ", size=10, color=ft.Colors.WHITE), bgcolor=ft.Colors.PURPLE_700, padding=3, border_radius=3),
            ft.Container(content=ft.Text("Sext", size=10, color=ft.Colors.WHITE), bgcolor=ft.Colors.TEAL_700, padding=3, border_radius=3),
        ], spacing=4, wrap=True)
        four_step_container.controls = [ft.Divider(height=12), ft.Text("4. Sunil Gondhalekar 4-Step Theory", size=15, weight=ft.FontWeight.BOLD, color=ft.Colors.GREEN_300 if dark else ft.Colors.GREEN_900), legend, ft.Row(step_btns, spacing=6, wrap=True), ft.Row(r1, spacing=4), ft.Row(r2, spacing=4)]

    def on_dasha_node_tap(node_key, can_expand):
        dismiss_keyboard()
        lords_chain = node_key.split(">")
        clear_all_highlights()
        state["dasha_planets"], state["dasha_node_key"] = set(lords_chain), node_key
        selected_info.value = f"Dasha Highlighted: {'-'.join(lords_chain)} [Purple]"

        primary_lord = lords_chain[0]
        related_lords = {p: f"Sub: {p}" for p in lords_chain[1:]}
        aspects = get_western_aspects(primary_lord, state["planets_deg"], orb=3.5)
        state["step_aspects"] = aspects
        for p, a in aspects.items():
            if p not in related_lords and p != primary_lord:
                related_lords[p] = f"Aspect: {a}"
        append_planets_to_log(f"Dasha {'-'.join(lords_chain)}", [primary_lord], related_lords)

        if can_expand:
            if node_key in state["expanded_nodes"]:
                for k in [k for k in state["expanded_nodes"] if k == node_key or k.startswith(node_key + ">")]:
                    state["expanded_nodes"].remove(k)
            else:
                state["expanded_nodes"].add(node_key)
        render_all()
        page.update()

    def build_dasha_level_ui(periods, level_idx, parent_key, prefix_lords):
        dark = is_dark_active()
        level_names = ["Dasha", "Bhukti", "Antara", "Sookshma", "Prana"]
        level_colors = [ft.Colors.INDIGO_200, ft.Colors.TEAL_200, ft.Colors.PURPLE_200, ft.Colors.AMBER_200, ft.Colors.BLUE_GREY_200] if dark else [ft.Colors.INDIGO_900, ft.Colors.TEAL_800, ft.Colors.DEEP_PURPLE_700, ft.Colors.BROWN_700, ft.Colors.BLUE_GREY_800]
        widgets = []
        now_dt = state["chart_dt"]
        for p in periods:
            node_key = f"{parent_key}>{p['lord']}" if parent_key else p["lord"]
            is_expanded = node_key in state["expanded_nodes"]
            is_running = (p["start"] <= now_dt <= p["end"])
            is_sel = (state["dasha_node_key"] == node_key)
            can_expand = (level_idx < 4)

            fmt = "%d-%b-%Y" if level_idx <= 1 else ("%d-%b-%y %H:%M" if level_idx == 2 else "%d-%b %H:%M:%S")
            card_bg = (ft.Colors.DEEP_PURPLE_900 if dark else ft.Colors.DEEP_PURPLE_100) if is_sel else (("#332B00" if dark else ft.Colors.YELLOW_100) if is_running else (("#181818" if level_idx == 0 else "#101010") if dark else (ft.Colors.GREY_100 if level_idx == 0 else ft.Colors.WHITE)))
            card_border = (ft.Colors.PURPLE_300 if dark else ft.Colors.DEEP_PURPLE_600) if is_sel else ((ft.Colors.AMBER_600 if dark else ft.Colors.AMBER_400) if is_running else (ft.Colors.GREY_800 if dark else ft.Colors.GREY_300))
            widgets.append(ft.Container(
                content=ft.Row([ft.Text(f"{('▼ ' if is_expanded else '▶ ') if can_expand else '• '}{'-'.join(prefix_lords + [p['lord']])} ({level_names[level_idx][0]})", size=12, weight=ft.FontWeight.BOLD, color=level_colors[level_idx]), ft.Text(f"{p['start'].strftime(fmt)}  →  {p['end'].strftime(fmt)}", size=11, color=ft.Colors.WHITE70 if dark else ft.Colors.BLACK87)], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
                bgcolor=card_bg, border=ft.border.all(1, card_border), border_radius=5, padding=ft.padding.symmetric(horizontal=8, vertical=6), margin=ft.margin.only(left=level_idx * 12, top=2, bottom=2),
                on_click=lambda e, nk=node_key, ce=can_expand: on_dasha_node_tap(nk, ce),
            ))
            if is_expanded and can_expand:
                widgets.extend(build_dasha_level_ui(generate_sub_periods(p["start"], p["days"], p["lord_idx"]), level_idx + 1, node_key, prefix_lords + [p["lord"]]))
        return widgets

    def render_vimshottari():
        if not state["mahadashas"]:
            return
        dark = is_dark_active()
        vimshottari_container.controls = [ft.Divider(height=15), ft.Text("5. Vimshottari Dasha (Tap Period to Highlight)", size=15, weight=ft.FontWeight.BOLD, color=ft.Colors.PURPLE_200 if dark else ft.Colors.DEEP_PURPLE_800), ft.Column(build_dasha_level_ui(state["mahadashas"], 0, "", []), spacing=2)]

    def build_frozen_table(headers, widths, data_rows, row_border_color, dark, row_ps_list=None, use_lazy_list=False, table_id="default", pass_row_idx=False):
        r_height = 40 if table_id in ("planets", "timeline") else 36
        hdr_height = 36

        frozen_col = [make_cell(headers[0], True, widths[0], cell_height=hdr_height)]
        header_row = ft.Row([make_cell(h, True, w, cell_height=hdr_height) for h, w in zip(headers[1:], widths[1:])], spacing=2)

        if use_lazy_list:
            list_items = []
            for idx, row in enumerate(data_rows):
                ps_set = set(row_ps_list[idx]) if row_ps_list else None
                r_idx_arg = idx if pass_row_idx else None
                row_widgets = [make_cell(row[0], False, widths[0], ps_set, r_idx_arg, cell_height=r_height)] + [
                    make_cell(val, False, w, ps_set, r_idx_arg, cell_height=r_height) for val, w in zip(row[1:], widths[1:])
                ]
                list_items.append(
                    ft.Container(
                        content=ft.Row(row_widgets, spacing=2),
                        border=ft.border.only(bottom=ft.BorderSide(1, row_border_color)),
                        height=r_height + 2,
                    )
                )
            full_header = ft.Row([make_cell(h, True, w, cell_height=hdr_height) for h, w in zip(headers, widths)], spacing=2)
            if table_id in scroll_rows_cache:
                cached_lv = scroll_rows_cache[table_id]["lv"]
                cached_hdr = scroll_rows_cache[table_id]["hdr"]
                cached_hdr.controls = full_header.controls
                cached_lv.controls = list_items
                return scroll_rows_cache[table_id]["root"]
            lv = ft.ListView(controls=list_items, height=420, spacing=0)
            root_row = ft.Row([ft.Column([full_header, lv], spacing=0)], scroll=ft.ScrollMode.ALWAYS)
            scroll_rows_cache[table_id] = {"root": root_row, "lv": lv, "hdr": full_header}
            return root_row

        scroll_rows = [ft.Container(content=header_row, height=hdr_height + 2)]
        frozen_col[0] = ft.Container(content=frozen_col[0], height=hdr_height + 2)

        for idx, row in enumerate(data_rows):
            ps_set = set(row_ps_list[idx]) if row_ps_list else None
            r_idx_arg = idx if pass_row_idx else None
            frozen_col.append(
                ft.Container(
                    content=make_cell(row[0], False, widths[0], ps_set, r_idx_arg, cell_height=r_height),
                    border=ft.border.only(bottom=ft.BorderSide(1, row_border_color)),
                    height=r_height + 2,
                )
            )
            scroll_rows.append(
                ft.Container(
                    content=ft.Row([make_cell(val, False, w, ps_set, r_idx_arg, cell_height=r_height) for val, w in zip(row[1:], widths[1:])], spacing=2),
                    border=ft.border.only(bottom=ft.BorderSide(1, row_border_color)),
                    height=r_height + 2,
                )
            )

        if table_id in scroll_rows_cache and "frozen_col" in scroll_rows_cache[table_id]:
            c_obj = scroll_rows_cache[table_id]
            c_obj["frozen_col"].controls = frozen_col
            c_obj["scroll_col"].controls = scroll_rows
            return c_obj["root"]

        f_col_ctrl = ft.Column(frozen_col, spacing=0)
        s_col_ctrl = ft.Column(scroll_rows, spacing=0)
        root_row = ft.Row(
            [
                ft.Container(content=f_col_ctrl, border=ft.border.only(right=ft.BorderSide(1.5, ft.Colors.INDIGO_400 if dark else ft.Colors.INDIGO_200)), padding=ft.padding.only(right=2)),
                ft.Row([s_col_ctrl], scroll=ft.ScrollMode.ALWAYS, expand=True),
            ],
            spacing=2,
            vertical_alignment=ft.CrossAxisAlignment.START,
        )
        scroll_rows_cache[table_id] = {"root": root_row, "frozen_col": f_col_ctrl, "scroll_col": s_col_ctrl}
        return root_row



    def render_tables():
        if not state["houses_data"] or not state["planets_data"]:
            return
        dark = is_dark_active()
        rb = ft.Colors.GREY_800 if dark else ft.Colors.GREY_300
        rp_table_container.controls = [ft.Text("1. Horary Ruling Planets" if state["is_horary"] else "1. Ruling Planets (RP)", size=15, weight=ft.FontWeight.BOLD, color=ft.Colors.TEAL_200 if dark else ft.Colors.TEAL_800), build_frozen_table(["Factor", "SGL", "STL", "SBL", "SSL"], [115, 46, 46, 46, 46], state["rp_data"], rb, dark, table_id="rp"), ft.Divider(height=10, color=ft.Colors.TRANSPARENT)]
        houses_table_container.controls = [ft.Text("2. Horary Placidus Houses" if state["is_horary"] else "2. Placidus Houses", size=15, weight=ft.FontWeight.BOLD, color=ft.Colors.INDIGO_200 if dark else ft.Colors.INDIGO_800), build_frozen_table(["House", "Sign", "Degree", "SGL", "STL", "SBL", "SSL", "SSSL"], [52, 46, 82, 42, 42, 42, 42, 42], state["houses_data"], rb, dark, table_id="houses")]
        planets_table_container.controls = [ft.Divider(height=12, color=ft.Colors.TRANSPARENT), ft.Text("3. Planets Positions (Underlined Bold = PS)", size=15, weight=ft.FontWeight.BOLD, color=ft.Colors.INDIGO_200 if dark else ft.Colors.INDIGO_800), build_frozen_table(["Planet", "Occ", "Position", "Sign", "PS", "Own(U)", "Own(T)", "SGL", "STL", "SBL", "SSL", "SSSL"], [60, 82, 82, 46, 46, 74, 74, 42, 42, 42, 42, 42], state["planets_data"], rb, dark, table_id="planets")]

    def render_timeline():
        td = state["timeline_data"]
        if not td:
            timeline_container.controls = []
            return
        dark = is_dark_active()
        rb = ft.Colors.GREY_800 if dark else ft.Colors.GREY_300

        house_headers = []
        house_widths = []
        for i in range(1, 13):
            house_headers.extend([f"H{i} SGL", f"H{i} STL", f"H{i} SBL"])
            house_widths.extend([52, 52, 52])

        planet_order = ["Su", "Mo", "Ma", "Ra", "Ju", "Sa", "Me", "Ke", "Ve"]
        planet_headers = []
        planet_widths = []
        for p in planet_order:
            planet_headers.extend([f"{p} SGL", f"{p} STL", f"{p} SBL", f"{p} Occ", f"{p} Own"])
            planet_widths.extend([52, 52, 52, 82, 74])

        headers = ["Time"] + house_headers + planet_headers
        widths = [72] + house_widths + planet_widths

        use_lazy = len(td["rows"]) > 30
        t_table = build_frozen_table(headers, widths, td["rows"], rb, dark, row_ps_list=td.get("row_ps_list"), use_lazy_list=use_lazy, table_id="timeline", pass_row_idx=True)

        timeline_container.controls = [
            ft.Text(
                f"Lagna CSL Changes (±{td['span_minutes']}m | {td['total_changes']} Transitions)",
                size=14,
                weight=ft.FontWeight.BOLD,
                color=ft.Colors.AMBER_300 if dark else ft.Colors.ORANGE_900,
            ),
            ft.Text(
                "H1–H12 (SGL, STL, SBL) → Su to Ve (SGL, STL, SBL, Occ, Own) | Tap any cell for row aspects & log",
                size=11,
                italic=True,
                color=ft.Colors.BLUE_GREY_200 if dark else ft.Colors.BLUE_GREY_700,
            ),
            ft.Divider(height=4, color=ft.Colors.TRANSPARENT),
            t_table,
        ]

    def render_all():
        render_tables()
        render_4step_panel()
        render_vimshottari()
        render_timeline()
        render_tap_log()

    save_name_input = ft.TextField(label="Chart Name", hint_text="e.g. Ramesh Birth / Horary 108")

    def confirm_save_chart(e):
        if not state["houses_data"]:
            return
        raw_name = save_name_input.value.strip() or f"Chart_{selected_date_state['date']}"
        safe_name = re.sub(r'[^a-zA-Z0-9_\- ]', '', raw_name).strip().replace(" ", "_")
        fpath = os.path.join(get_save_dir(), f"{safe_name}.kpz")
        save_obj = {
            "title": raw_name, "lat": lat_input.value, "lon": lon_input.value,
            "date": selected_date_state["date"], "time": f"{hour_dropdown.value}:{min_dropdown.value}:{sec_dropdown.value}",
            "ayanamsa": state["ayanamsa"], "moon_deg": state["moon_deg"],
            "is_horary": state["is_horary"], "horary_num": state["horary_num"],
            "ps_planets": list(state["ps_planets"]),
            "rp_data": state["rp_data"], "houses_data": state["houses_data"], "planets_data": state["planets_data"],
            "planets_deg": state["planets_deg"], "planets_lords": state["planets_lords"], "cusps_lords": state["cusps_lords"],
        }
        with gzip.open(fpath, "wt", encoding="utf-8") as f:
            json.dump(save_obj, f, separators=(",", ":"))
        kb = round(os.path.getsize(fpath) / 1024.0, 2)
        close_overlay(save_dialog)
        status_text.value = f"Saved '{raw_name}' ({kb} KB) Offline!"
        page.update()

    save_dialog = ft.AlertDialog(
        title=ft.Text("Save Chart Offline (~1 KB)"),
        content=save_name_input,
        actions=[ft.TextButton("Cancel", on_click=lambda e: close_overlay(save_dialog)), ft.ElevatedButton("Save", on_click=confirm_save_chart)],
    )


    def open_save_dialog(e):
        dismiss_keyboard()
        if not state["houses_data"]:
            status_text.value = "Generate a chart first before saving!"
            page.update()
            return
        save_name_input.value = f"Horary_{state['horary_num']}_{selected_date_state['date']}" if state["is_horary"] else f"Chart_{selected_date_state['date']}_{hour_dropdown.value}{min_dropdown.value}"
        open_overlay(save_dialog)

    saved_list_col = ft.Column(scroll=ft.ScrollMode.AUTO, height=300)
    saved_dialog = ft.AlertDialog(title=ft.Text("Saved Offline Charts"), content=saved_list_col, actions=[ft.TextButton("Close", on_click=lambda e: close_overlay(saved_dialog))])

    def load_saved_file(fpath):
        try:
            with gzip.open(fpath, "rt", encoding="utf-8") as f:
                data = json.load(f)
            dt_ist = datetime.strptime(f"{data['date']} {data['time']}", "%Y-%m-%d %H:%M:%S")
            lat_input.value, lon_input.value = str(data["lat"]), str(data["lon"])
            selected_date_state["date"], date_btn.text = data["date"], f"Date: {data['date']}"
            hh, mm, ss = data["time"].split(":")
            hour_dropdown.value, min_dropdown.value, sec_dropdown.value = hh, mm, ss
            sync_to_timeline(force=True)
            state["is_horary"], state["horary_num"] = data.get("is_horary", False), data.get("horary_num")
            horary_input.value = str(state["horary_num"]) if state["horary_num"] else ""
            state["ps_planets"] = set(data.get("ps_planets", []))
            state["rp_data"], state["houses_data"], state["planets_data"] = data["rp_data"], data["houses_data"], data["planets_data"]
            state["planets_deg"], state["planets_lords"], state["cusps_lords"] = data["planets_deg"], data["planets_lords"], data["cusps_lords"]
            state["moon_deg"], state["ayanamsa"], state["chart_dt"] = data["moon_deg"], data["ayanamsa"], dt_ist
            state["mahadashas"] = get_mahadashas(data["moon_deg"], dt_ist)
            state["expanded_nodes"], state["timeline_data"], state["tap_log"] = set(), None, []
            clear_all_highlights()
            scroll_rows_cache.clear()
            horary_banner.content.value = f"KP HORARY MODE — Number #{state['horary_num']}"
            horary_banner.visible = state["is_horary"]
            status_text.value = f"Loaded Offline: {data.get('title')} ({data['date']} {data['time']})"
            close_overlay(saved_dialog)
            render_all()
            page.update()
        except Exception as ex:
            status_text.value = f"Load Error: {str(ex)}"
            page.update()

    def delete_saved_file(fpath):
        if os.path.exists(fpath):
            os.remove(fpath)
        open_saved_list(None)

    def open_saved_list(e):
        dismiss_keyboard()
        sdir = get_save_dir()
        files = sorted([f for f in os.listdir(sdir) if f.endswith(".kpz")], reverse=True)
        saved_list_col.controls = []
        if not files:
            saved_list_col.controls.append(ft.Text("No saved charts yet."))
        else:
            for fn in files:
                fp = os.path.join(sdir, fn)
                kb = round(os.path.getsize(fp) / 1024.0, 2)
                saved_list_col.controls.append(ft.Row([
                    ft.TextButton(text=f"{fn[:-4]} ({kb} KB)", on_click=lambda e, p=fp: load_saved_file(p), expand=True),
                    ft.IconButton(icon=ft.Icons.DELETE, icon_color=ft.Colors.RED_400, on_click=lambda e, p=fp: delete_saved_file(p)),
                ]))
        open_overlay(saved_dialog)

    def calculate_chart(e):
        dismiss_keyboard()
        try:
            horary_raw = horary_input.value.strip()
            horary_val = None
            if horary_raw != "":
                if not horary_raw.isdigit() or not (1 <= int(horary_raw) <= 249):
                    status_text.value = "Error: Horary Number must be 1 to 249!"
                    page.update()
                    return
                horary_val = int(horary_raw)

            loading_ring.visible = True
            status_text.value = "Connecting to Swiss Ephemeris Server (may take 30-50s if waking up)..."
            page.update()

            lat, lon = float(lat_input.value.strip()), float(lon_input.value.strip())
            date_str = selected_date_state["date"]
            time_str = f"{hour_dropdown.value}:{min_dropdown.value}:{sec_dropdown.value}"
            dt_ist = datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M:%S")

            payload = json.dumps({"lat": lat, "lon": lon, "date": date_str, "time": time_str, "ayanamsa_type": ayanamsa_dropdown.value, "node_type": node_dropdown.value, "use_geocentric": geocentric_switch.value, "horary_num": horary_val}).encode("utf-8")
            req = urllib.request.Request(API_URL, data=payload, headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = json.loads(resp.read().decode("utf-8"))

            state["is_horary"], state["horary_num"] = data.get("is_horary", False), horary_val
            state["ps_planets"] = set(data.get("ps_planets", []))
            state["rp_data"], state["houses_data"], state["planets_data"] = data["rp_data"], data["houses_data"], data["planets_data"]
            state["planets_deg"], state["planets_lords"], state["cusps_lords"] = data["planets_deg"], data["planets_lords"], data["cusps_lords"]
            state["moon_deg"], state["ayanamsa"], state["chart_dt"] = data["moon_deg"], data["ayanamsa"], dt_ist
            state["mahadashas"] = get_mahadashas(data["moon_deg"], dt_ist)
            state["expanded_nodes"], state["tap_log"] = set(), []
            clear_all_highlights()
            scroll_rows_cache.clear()

            horary_banner.content.value = f"KP HORARY MODE ACTIVE — Number #{horary_val}"
            horary_banner.visible = state["is_horary"]

            ayan = data["ayanamsa"]
            ad, am = int(ayan), int((ayan - int(ayan)) * 60)
            as_sec = round((((ayan - ad) * 60) - am) * 60, 2)
            status_text.value = f"[{'Horary #' + str(horary_val) if state['is_horary'] else 'Natal/Transit'}] Ayanamsa: {ad:02d}°{am:02d}'{as_sec:05.2f}\""
            render_all()
        except Exception as ex:
            status_text.value = f"Error: {str(ex)}"
        finally:
            loading_ring.visible = False
            page.update()

    tl_loading_ring = ft.ProgressRing(width=18, height=18, stroke_width=2, visible=False)
    tl_status_text = ft.Text("", size=11, italic=True, color=ft.Colors.AMBER_400)

    def fetch_csl_timeline(span_mins):
        dismiss_keyboard()
        try:
            tl_loading_ring.visible = True
            tl_status_text.value = f"Calculating Lagna CSL transitions (±{span_mins} mins)..."
            page.update()
            tl_time_str = f"{tl_hour_dropdown.value}:{tl_min_dropdown.value}:{tl_sec_dropdown.value}"
            payload = json.dumps({
                "lat": float(tl_lat_input.value.strip()),
                "lon": float(tl_lon_input.value.strip()),
                "date": tl_date_state["date"],
                "time": tl_time_str,
                "ayanamsa_type": ayanamsa_dropdown.value,
                "node_type": node_dropdown.value,
                "use_geocentric": geocentric_switch.value,
                "span_minutes": span_mins
            }).encode("utf-8")
            req = urllib.request.Request(TIMELINE_API_URL, data=payload, headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=60) as resp:
                state["timeline_data"] = json.loads(resp.read().decode("utf-8"))
            scroll_rows_cache.pop("timeline", None)
            tl_status_text.value = f"Ready: {state['timeline_data']['total_changes']} transitions around {tl_date_state['date']} {tl_time_str}"
            render_timeline()
        except Exception as ex:
            tl_status_text.value = f"Timeline Error: {str(ex)}"
        finally:
            tl_loading_ring.visible = False
            page.update()

    go_btn = ft.ElevatedButton(text="Go to Houses & Planets", icon=ft.Icons.CLOUD_SYNC, bgcolor=ft.Colors.INDIGO_700, color=ft.Colors.WHITE, on_click=calculate_chart, expand=True, height=42)
    save_btn = ft.ElevatedButton(text="Save", icon=ft.Icons.SAVE, bgcolor=ft.Colors.TEAL_700, color=ft.Colors.WHITE, on_click=open_save_dialog, height=38)
    load_btn = ft.ElevatedButton(text="Saved", icon=ft.Icons.FOLDER_OPEN, bgcolor=ft.Colors.BLUE_GREY_700, color=ft.Colors.WHITE, on_click=open_saved_list, height=38)

    csl_30m_btn = ft.ElevatedButton(text="Lagna CSL (±30m)", icon=ft.Icons.TIMELINE, bgcolor=ft.Colors.DEEP_ORANGE_700, color=ft.Colors.WHITE, on_click=lambda e: fetch_csl_timeline(30), height=38)
    csl_12h_btn = ft.ElevatedButton(text="Lagna CSL (±12h)", icon=ft.Icons.SCHEDULE, bgcolor=ft.Colors.BROWN_700, color=ft.Colors.WHITE, on_click=lambda e: fetch_csl_timeline(720), height=38)
    sync_tl_btn = ft.IconButton(icon=ft.Icons.SYNC, tooltip="Copy Main Lat/Lon/Date/Time", on_click=lambda e: (dismiss_keyboard(), sync_to_timeline(force=True), setattr(tl_status_text, "value", "Synced with Main Inputs"), page.update()))

    def clear_tap_log(e):
        dismiss_keyboard()
        state["tap_log"] = []
        render_tap_log()
        page.update()

    clear_log_btn = ft.TextButton("Clear Log", icon=ft.Icons.DELETE_SWEEP, on_click=clear_tap_log)

    apply_theme_colors()
    render_tap_log()

    zoomable_tables = ft.InteractiveViewer(
        min_scale=0.8,
        max_scale=3.0,
        pan_enabled=True,
        scale_enabled=True,
        content=ft.Column([
            rp_table_container,
            houses_table_container,
            planets_table_container,
        ]),
    )

    separate_timeline_section = ft.Container(
        content=ft.Column([
            ft.Divider(height=15),
            ft.Row([
                ft.Text("6. Lagna CSL Timeline (±30m / ±12h)", size=15, weight=ft.FontWeight.BOLD, color=ft.Colors.DEEP_ORANGE_400),
                sync_tl_btn,
            ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
            ft.Row([tl_lat_input, tl_lon_input], spacing=8),
            ft.Row([tl_date_btn], spacing=8),
            ft.Row([tl_hour_dropdown, tl_min_dropdown, tl_sec_dropdown], spacing=6),
            ft.Row([csl_30m_btn, csl_12h_btn, tl_loading_ring], spacing=6, wrap=True),
            tl_status_text,
            timeline_container,
        ], spacing=6),
    )

    bottom_tap_log_section = ft.Container(
        content=ft.Column([
            ft.Divider(height=15),
            ft.Row([
                ft.Text("7. Selected Planets Significators Log", size=14, weight=ft.FontWeight.BOLD, color=ft.Colors.CYAN_400),
                clear_log_btn,
            ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
            tap_log_list_col,
        ], spacing=6),
    )

    main_scroll_view = ft.Column([
        dummy_focus, app_title,
        ft.Container(content=theme_selector, alignment=ft.alignment.center, padding=ft.padding.only(bottom=4)),
        city_dropdown,
        ft.Row([location_search_input, search_loc_btn], spacing=6),
        ft.Row([lat_input, lon_input], spacing=8),
        ft.Row([date_btn], spacing=8),
        ft.Row([hour_dropdown, min_dropdown, sec_dropdown], spacing=6),
        ft.Row([ayanamsa_dropdown, node_dropdown], spacing=8),
        ft.Row([horary_input, clear_horary_btn, geocentric_switch], spacing=6),
        ft.Row([go_btn, loading_ring], alignment=ft.MainAxisAlignment.CENTER, spacing=8),
        ft.Row([save_btn, load_btn], spacing=6),
        horary_banner, status_text, selected_info, ft.Divider(),
        zoomable_tables,
        four_step_container, vimshottari_container,
        separate_timeline_section,
        bottom_tap_log_section,
    ], scroll=ft.ScrollMode.AUTO, expand=True)

    root_stack = ft.Stack([
        ft.SafeArea(content=main_scroll_view, expand=True),
        anim_toast,
    ], expand=True)

    page.add(root_stack)

ft.app(target=main)







