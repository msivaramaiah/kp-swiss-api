from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional
from datetime import datetime, timedelta
import math
import swisseph as swe

app = FastAPI(title="KP Astrology Pro Swiss Ephemeris API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

SIGNS = ["Ari", "Tau", "Gem", "Can", "Leo", "Vir", "Lib", "Sco", "Sag", "Cap", "Aqu", "Pis"]
SIGN_LORDS = ["Ma", "Ve", "Me", "Mo", "Su", "Me", "Ve", "Ma", "Ju", "Sa", "Sa", "Ju"]
DASHA_LORDS = ["Ke", "Ve", "Su", "Mo", "Ma", "Ra", "Ju", "Sa", "Me"]
DASHA_YEARS = [7, 20, 6, 10, 7, 18, 16, 19, 17]
WEEKDAY_LORDS = ["Mo", "Ma", "Me", "Ju", "Ve", "Sa", "Su"]

class ChartRequest(BaseModel):
    lat: float
    lon: float
    date: str
    time: str
    tz_offset: float = 5.5
    ayanamsa_type: str = "KP_NKPA"
    node_type: str = "MEAN"
    use_geocentric: bool = False
    horary_num: Optional[int] = None

class CslTimelineRequest(BaseModel):
    lat: float
    lon: float
    date: str
    time: str
    tz_offset: float = 5.5
    ayanamsa_type: str = "KP_NKPA"
    node_type: str = "MEAN"
    use_geocentric: bool = False
    span_minutes: int = 30

def norm360(d):
    return d % 360.0

def to_geocentric_lat(geo_lat_deg):
    e2 = 0.00669437999014
    rad = math.radians(geo_lat_deg)
    geoc_rad = math.atan((1.0 - e2) * math.tan(rad))
    return math.degrees(geoc_rad)

def calc_nkpa_ayanamsa(jd_ut):
    jd_1900 = swe.julday(1900, 1, 1, 0.0)
    years_diff = (jd_ut - jd_1900) / 365.2421988
    return 22.37145 + (years_diff * 50.2388475) / 3600.0

def format_dms_only(deg):
    deg = norm360(deg)
    rem = deg % 30
    d = int(rem)
    m_f = (rem - d) * 60.0
    m = int(m_f)
    s = int(round((m_f - m) * 60.0))
    if s == 60:
        s = 0
        m += 1
    if m == 60:
        m = 0
        d += 1
    return f"{d:02d}°{m:02d}'{s:02d}\""

def build_kp_249_table():
    table = {}
    h_num = 1
    for nak_idx in range(27):
        nak_start_deg = (nak_idx * 800.0) / 60.0
        star_lord_idx = nak_idx % 9
        curr_deg = nak_start_deg
        for i in range(9):
            sub_idx = (star_lord_idx + i) % 9
            span_deg = ((DASHA_YEARS[sub_idx] / 120.0) * 800.0) / 60.0
            end_deg = curr_deg + span_deg
            sign_start = int(curr_deg // 30.0)
            sign_end = int((end_deg - 1e-9) // 30.0)
            if sign_start != sign_end and sign_end < 12:
                boundary_deg = sign_end * 30.0
                table[h_num] = curr_deg
                h_num += 1
                table[h_num] = boundary_deg
                h_num += 1
            else:
                table[h_num] = curr_deg
                h_num += 1
            curr_deg = end_deg
    return table

KP_249_START_DEG = build_kp_249_table()

def get_horary_placidus_cusps(target_asc_nirayana, ayanamsa, calc_lat):
    target_asc_trop = norm360(target_asc_nirayana + ayanamsa)
    eps = 23.4392911
    asc_rad = math.radians(target_asc_trop)
    eps_rad = math.radians(eps)
    lat_rad = math.radians(calc_lat)
    y = -math.cos(asc_rad)
    x = math.sin(asc_rad) * math.cos(eps_rad) + math.tan(lat_rad) * math.sin(eps_rad)
    armc = norm360(math.degrees(math.atan2(y, x)))
    for _ in range(15):
        cusps_t, _ = swe.houses_armc(armc, calc_lat, eps, b'P')
        diff = (target_asc_trop - cusps_t[0] + 180.0) % 360.0 - 180.0
        if abs(diff) < 1e-7:
            break
        armc = norm360(armc + diff)
    cusps_trop, _ = swe.houses_armc(armc, calc_lat, eps, b'P')
    cusps_nirayana = [norm360(c - ayanamsa) for c in cusps_trop[:12]]
    cusps_nirayana[0] = norm360(target_asc_nirayana)
    return cusps_nirayana

def get_kp_lords_5(deg):
    deg = norm360(deg)
    sign_idx = int(deg // 30)
    sign_name = SIGNS[sign_idx]
    sign_lord = SIGN_LORDS[sign_idx]

    total_mins = deg * 60.0
    nak_idx = int(total_mins // 800.0)
    star_lord_idx = nak_idx % 9
    star_lord = DASHA_LORDS[star_lord_idx]
    rem_nak = total_mins % 800.0

    sub_lord, sub_start, sub_span, sub_lord_idx = "", 0.0, 0.0, 0
    for i in range(9):
        idx = (star_lord_idx + i) % 9
        span = (DASHA_YEARS[idx] / 120.0) * 800.0
        if rem_nak < sub_start + span or i == 8:
            sub_lord, sub_span, sub_lord_idx = DASHA_LORDS[idx], span, idx
            break
        sub_start += span

    rem_sub = rem_nak - sub_start
    ss_lord, ss_start, ss_span, ss_lord_idx = "", 0.0, 0.0, 0
    for i in range(9):
        idx = (sub_lord_idx + i) % 9
        span = (DASHA_YEARS[idx] / 120.0) * sub_span
        if rem_sub < ss_start + span or i == 8:
            ss_lord, ss_span, ss_lord_idx = DASHA_LORDS[idx], span, idx
            break
        ss_start += span

    rem_ss = rem_sub - ss_start
    sss_lord, sss_start = "", 0.0
    for i in range(9):
        idx = (ss_lord_idx + i) % 9
        span = (DASHA_YEARS[idx] / 120.0) * ss_span
        if rem_ss < sss_start + span or i == 8:
            sss_lord = DASHA_LORDS[idx]
            break
        sss_start += span

    return sign_name, sign_lord, star_lord, sub_lord, ss_lord, sss_lord

def get_house_for_planet(p_deg, cusps, cusp_orb=3.3333):
    base_idx = 0
    for i in range(12):
        c_start = cusps[i]
        c_end = cusps[(i + 1) % 12]
        if c_start < c_end:
            if c_start <= p_deg < c_end:
                base_idx = i
                break
        else:
            if p_deg >= c_start or p_deg < c_end:
                base_idx = i
                break

    base_h = f"H{base_idx + 1}"
    next_idx = (base_idx + 1) % 12
    next_cusp_deg = cusps[next_idx]
    diff_to_next = (next_cusp_deg - p_deg) % 360.0
    if 0 < diff_to_next <= cusp_orb:
        next_h = f"H{next_idx + 1}"
        return f"{base_h}, {next_h} (Conj)", base_h
    return base_h, base_h

def get_cusps_at_dt(dt_local, calc_lat, lon, ayanamsa_type, tz_offset=5.5):
    dt_utc = dt_local - timedelta(hours=tz_offset)
    hour_dec = dt_utc.hour + dt_utc.minute / 60.0 + dt_utc.second / 3600.0
    jd_ut = swe.julday(dt_utc.year, dt_utc.month, dt_utc.day, hour_dec)
    if ayanamsa_type == "KP_NKPA":
        ayan = calc_nkpa_ayanamsa(jd_ut)
        cusps_trop, _ = swe.houses_ex(jd_ut, calc_lat, lon, b'P', 0)
        return [norm360(c - ayan) for c in cusps_trop[:12]], jd_ut, ayan
    else:
        swe.set_sid_mode(swe.SIDM_KRISHNAMURTI if ayanamsa_type == "KP_OLD" else swe.SIDM_KRISHNAMURTI_VP291)
        ayan = swe.get_ayanamsa_ut(jd_ut)
        cusps_t, _ = swe.houses_ex(jd_ut, calc_lat, lon, b'P', swe.FLG_SIDEREAL)
        return list(cusps_t[:12]), jd_ut, ayan

from fastapi.responses import FileResponse

@app.get("/")
def serve_web_app():
    return FileResponse("index.html")

@app.post("/calculate")
def calculate_kp(req: ChartRequest):
    try:
        if req.horary_num is not None and not (1 <= req.horary_num <= 249):
            raise HTTPException(status_code=400, detail="Horary Number must be between 1 and 249.")

        dt_ist = datetime.strptime(f"{req.date} {req.time}", "%Y-%m-%d %H:%M:%S")
        calc_lat = to_geocentric_lat(req.lat) if req.use_geocentric else req.lat

        if req.horary_num is not None:
            _, jd_ut, ayanamsa = get_cusps_at_dt(dt_ist, calc_lat, req.lon, req.ayanamsa_type, req.tz_offset)
            horary_asc_deg = KP_249_START_DEG[req.horary_num]
            cusps = get_horary_placidus_cusps(horary_asc_deg, ayanamsa, calc_lat)
        else:
            cusps, jd_ut, ayanamsa = get_cusps_at_dt(dt_ist, calc_lat, req.lon, req.ayanamsa_type, req.tz_offset)

        use_manual_ayan = (req.ayanamsa_type == "KP_NKPA")
        flags = (swe.FLG_MOSEPH | swe.FLG_SPEED) if use_manual_ayan else (swe.FLG_MOSEPH | swe.FLG_SIDEREAL | swe.FLG_SPEED)
        rahu_id = swe.TRUE_NODE if req.node_type == "TRUE" else swe.MEAN_NODE

        p_ids = {
            "Su": swe.SUN, "Mo": swe.MOON, "Ma": swe.MARS,
            "Me": swe.MERCURY, "Ju": swe.JUPITER, "Ve": swe.VENUS,
            "Sa": swe.SATURN, "Ra": rahu_id
        }

        planets = {}
        for name, pid in p_ids.items():
            xx, _ = swe.calc_ut(jd_ut, pid, flags)
            lon_val = norm360(xx[0] - ayanamsa) if use_manual_ayan else norm360(xx[0])
            planets[name] = (lon_val, xx[3] < 0)

        ra_lon, ra_ret = planets["Ra"]
        planets["Ke"] = (norm360(ra_lon + 180.0), ra_ret)

        occupied_houses, occupied_star_lords = set(), set()
        planets_deg_map, planets_lords_map, planet_occ_map = {}, {}, {}

        for p_name, (p_deg, _) in planets.items():
            h_loc_display, base_h = get_house_for_planet(p_deg, cusps)
            _, sgl, stl, sbl, ssl, sssl = get_kp_lords_5(p_deg)
            occupied_houses.add(base_h)
            occupied_star_lords.add(stl)
            planets_deg_map[p_name] = p_deg
            planets_lords_map[p_name] = [sgl, stl, sbl, ssl, sssl]
            planet_occ_map[p_name] = h_loc_display

        houses_list, cusps_lords_list = [], []
        house_owners = {p: [] for p in planets.keys()}

        for i, c_deg in enumerate(cusps):
            h_label = f"H{i+1}"
            s_name, sgl, stl, sbl, ssl, sssl = get_kp_lords_5(c_deg)
            houses_list.append([h_label, s_name, format_dms_only(c_deg), sgl, stl, sbl, ssl, sssl])
            cusps_lords_list.append([sgl, stl, sbl, ssl, sssl])
            if sgl in house_owners:
                house_owners[sgl].append(h_label)

        planets_list = []
        ps_planets = []
        for p_name, (p_deg, is_retro) in planets.items():
            h_loc = planet_occ_map[p_name]
            s_name = SIGNS[int(norm360(p_deg) // 30)]
            sgl, stl, sbl, ssl, sssl = planets_lords_map[p_name]
            others_in_star = [op for op, lords in planets_lords_map.items() if lords[1] == p_name and op != p_name]
            has_ps = (len(others_in_star) == 0)
            if has_ps:
                ps_planets.append(p_name)
            ps_val = "True" if has_ps else "-"
            owned = house_owners.get(p_name, [])
            own_u = [h for h in owned if h not in occupied_houses]
            own_t = [h for h in owned if h in occupied_houses]
            display_name = f"{p_name} (R)" if (is_retro and p_name not in ["Ra", "Ke"]) else p_name
            # Column order: Planet, Occ, Sign, Position, PS, Own(U), Own(T), SGL, STL, SBL, SSL, SSSL
            planets_list.append([
                display_name, h_loc, s_name, format_dms_only(p_deg),
                ps_val, ", ".join(own_u) if own_u else "-", ", ".join(own_t) if own_t else "-",
                sgl, stl, sbl, ssl, sssl
            ])

        day_lord = WEEKDAY_LORDS[(dt_ist - timedelta(hours=6)).weekday()]
        _, asc_sgl, asc_stl, asc_sbl, asc_ssl, _ = get_kp_lords_5(cusps[0])
        _, mo_sgl, mo_stl, mo_sbl, mo_ssl, _ = get_kp_lords_5(planets["Mo"][0])
        asc_label = f"Horary Asc (#{req.horary_num})" if req.horary_num is not None else "Ascendant"

        rp_list = [
            ["Day Lord", day_lord, "-", "-", "-"],
            ["Moon", mo_sgl, mo_stl, mo_sbl, mo_ssl],
            [asc_label, asc_sgl, asc_stl, asc_sbl, asc_ssl],
        ]

        return {
            "ayanamsa": ayanamsa,
            "moon_deg": planets["Mo"][0],
            "is_horary": req.horary_num is not None,
            "horary_num": req.horary_num,
            "ps_planets": ps_planets,
            "rp_data": rp_list,
            "houses_data": houses_list,
            "planets_data": planets_list,
            "planets_deg": planets_deg_map,
            "planets_lords": planets_lords_map,
            "cusps_lords": cusps_lords_list,
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.post("/csl_timeline")
def csl_timeline(req: CslTimelineRequest):
    try:
        base_dt = datetime.strptime(f"{req.date} {req.time}", "%Y-%m-%d %H:%M:%S")
        calc_lat = to_geocentric_lat(req.lat) if req.use_geocentric else req.lat
        start_dt = base_dt - timedelta(minutes=req.span_minutes)
        end_dt = base_dt + timedelta(minutes=req.span_minutes)

        step_sec = 15
        transitions = []

        def get_lagna_sub(dt_val):
            cusps, _, _ = get_cusps_at_dt(dt_val, calc_lat, req.lon, req.ayanamsa_type, req.tz_offset)
            _, sgl, stl, sbl, _, _ = get_kp_lords_5(cusps[0])
            return (sgl, stl, sbl), cusps

        curr_dt = start_dt
        prev_lords, prev_cusps = get_lagna_sub(curr_dt)
        transitions.append((curr_dt, prev_cusps))

        while curr_dt < end_dt:
            next_dt = min(curr_dt + timedelta(seconds=step_sec), end_dt)
            next_lords, next_cusps = get_lagna_sub(next_dt)
            if next_lords != prev_lords:
                lo, hi = curr_dt, next_dt
                while (hi - lo).total_seconds() > 1:
                    mid = lo + timedelta(seconds=(hi - lo).total_seconds() // 2)
                    mid_lords, _ = get_lagna_sub(mid)
                    if mid_lords == prev_lords:
                        lo = mid
                    else:
                        hi = mid
                _, exact_cusps = get_lagna_sub(hi)
                transitions.append((hi, exact_cusps))
                prev_lords = next_lords
            curr_dt = next_dt

        planet_order = ["Su", "Mo", "Ma", "Ra", "Ju", "Sa", "Me", "Ke", "Ve"]
        p_ids = {
            "Su": swe.SUN, "Mo": swe.MOON, "Ma": swe.MARS,
            "Ra": swe.TRUE_NODE if req.node_type == "TRUE" else swe.MEAN_NODE,
            "Ju": swe.JUPITER, "Sa": swe.SATURN, "Me": swe.MERCURY,
            "Ve": swe.VENUS
        }
        use_manual = (req.ayanamsa_type == "KP_NKPA")
        flags = (swe.FLG_MOSEPH | swe.FLG_SPEED) if use_manual else (swe.FLG_MOSEPH | swe.FLG_SIDEREAL | swe.FLG_SPEED)

        rows = []
        row_ps_list = []
        row_planets_deg = []

        for t_dt, cusps in transitions:
            house_cols = []
            house_owners = {p: [] for p in planet_order}
            for i, c_deg in enumerate(cusps):
                _, h_sgl, h_stl, h_sbl, _, _ = get_kp_lords_5(c_deg)
                house_cols.extend([h_sgl, h_stl, h_sbl])
                if h_sgl in house_owners:
                    house_owners[h_sgl].append(f"H{i+1}")

            _, jd_t, ayan_t = get_cusps_at_dt(t_dt, calc_lat, req.lon, req.ayanamsa_type, req.tz_offset)
            p_degs = {}
            for p_name, pid in p_ids.items():
                xx, _ = swe.calc_ut(jd_t, pid, flags)
                p_degs[p_name] = norm360(xx[0] - ayan_t) if use_manual else norm360(xx[0])
            p_degs["Ke"] = norm360(p_degs["Ra"] + 180.0)
            row_planets_deg.append(p_degs)

            p_lords_temp = {}
            for p_name in planet_order:
                _, p_sgl, p_stl, p_sbl, _, _ = get_kp_lords_5(p_degs[p_name])
                p_lords_temp[p_name] = (p_sgl, p_stl, p_sbl)

            ps_t = [
                p for p in planet_order
                if len([op for op in planet_order if p_lords_temp[op][1] == p and op != p]) == 0
            ]
            row_ps_list.append(ps_t)

            planet_cols = []
            for p_name in planet_order:
                p_sgl, p_stl, p_sbl = p_lords_temp[p_name]
                occ_h, _ = get_house_for_planet(p_degs[p_name], cusps)
                own_h = ", ".join(house_owners[p_name]) if house_owners[p_name] else "-"
                planet_cols.extend([p_sgl, p_stl, p_sbl, occ_h, own_h])

            rows.append([t_dt.strftime("%H:%M:%S")] + house_cols + planet_cols)

        return {
            "span_minutes": req.span_minutes,
            "base_time": req.time,
            "total_changes": len(rows),
            "rows": rows,
            "row_ps_list": row_ps_list,
            "row_planets_deg": row_planets_deg,
        }
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
