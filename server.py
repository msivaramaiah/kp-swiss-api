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
    date: str                       # YYYY-MM-DD
    time: str                       # HH:MM:SS (IST)
    ayanamsa_type: str = "KP_NKPA"  # "KP_NKPA", "KP_NEW", "KP_OLD"
    node_type: str = "MEAN"         # "MEAN" or "TRUE"
    use_geocentric: bool = False
    horary_num: Optional[int] = None  # 1 to 249 (None = Normal Chart)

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
    ayan = 22.37145 + (years_diff * 50.2388475) / 3600.0
    return ayan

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

# --- KP HORARY 1 TO 249 SUB-LORD TABLE GENERATOR ---
def build_kp_249_table():
    # Generates exact starting Nirayana longitude for Horary Numbers 1 to 249
    # Splits 243 subs at sign boundaries (29°30'33.33" etc.) to create 249 entries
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
                # Sub crosses sign boundary -> Split into two Horary numbers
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

def get_horary_placidus_cusps(target_asc_nirayana, ayanamsa, calc_lat, lon):
    # Finds exact Sidereal Time (ARMC) that produces target_asc_nirayana at given latitude
    target_asc_trop = norm360(target_asc_nirayana + ayanamsa)
    eps = 23.4392911  # Mean obliquity of ecliptic

    # Approximate initial ARMC from Ascendant
    asc_rad = math.radians(target_asc_trop)
    eps_rad = math.radians(eps)
    lat_rad = math.radians(calc_lat)

    y = -math.cos(asc_rad)
    x = math.sin(asc_rad) * math.cos(eps_rad) + math.tan(lat_rad) * math.sin(eps_rad)
    armc = norm360(math.degrees(math.atan2(y, x)))

    # Newton-Raphson / Secant refinement for exact Placidus Ascendant match
    for _ in range(15):
        cusps_t, _ = swe.houses_armc(armc, calc_lat, eps, b'P')
        curr_asc = cusps_t[0]
        diff = (target_asc_trop - curr_asc + 180.0) % 360.0 - 180.0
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

def get_house_for_planet(p_deg, cusps):
    for i in range(12):
        c_start = cusps[i]
        c_end = cusps[(i + 1) % 12]
        if c_start < c_end:
            if c_start <= p_deg < c_end:
                return f"H{i+1}"
        else:
            if p_deg >= c_start or p_deg < c_end:
                return f"H{i+1}"
    return "H1"

@app.get("/")
def health_check():
    return {"status": "online", "engine": "Swiss Ephemeris KP Pro v3 (Horary 1-249 Enabled)"}

@app.post("/calculate")
def calculate_kp(req: ChartRequest):
    try:
        if req.horary_num is not None:
            if not (1 <= req.horary_num <= 249):
                raise HTTPException(status_code=400, detail="Horary Number must be between 1 and 249.")

        dt_ist = datetime.strptime(f"{req.date} {req.time}", "%Y-%m-%d %H:%M:%S")
        dt_utc = dt_ist - timedelta(hours=5, minutes=30)
        hour_dec = dt_utc.hour + dt_utc.minute / 60.0 + dt_utc.second / 3600.0
        jd_ut = swe.julday(dt_utc.year, dt_utc.month, dt_utc.day, hour_dec)

        calc_lat = to_geocentric_lat(req.lat) if req.use_geocentric else req.lat

        if req.ayanamsa_type == "KP_NKPA":
            ayanamsa = calc_nkpa_ayanamsa(jd_ut)
            flags = swe.FLG_MOSEPH | swe.FLG_SPEED
            use_manual_ayan = True
        else:
            if req.ayanamsa_type == "KP_OLD":
                swe.set_sid_mode(swe.SIDM_KRISHNAMURTI)
            else:
                swe.set_sid_mode(swe.SIDM_KRISHNAMURTI_VP291)
            ayanamsa = swe.get_ayanamsa_ut(jd_ut)
            flags = swe.FLG_MOSEPH | swe.FLG_SIDEREAL | swe.FLG_SPEED
            use_manual_ayan = False

        # --- CUSPS CALCULATION: HORARY (1-249) vs NORMAL ---
        if req.horary_num is not None:
            horary_asc_deg = KP_249_START_DEG[req.horary_num]
            cusps = get_horary_placidus_cusps(horary_asc_deg, ayanamsa, calc_lat, req.lon)
        else:
            if use_manual_ayan:
                cusps_trop, _ = swe.houses_ex(jd_ut, calc_lat, req.lon, b'P', 0)
                cusps = [norm360(c - ayanamsa) for c in cusps_trop[:12]]
            else:
                cusps_tuple, _ = swe.houses_ex(jd_ut, calc_lat, req.lon, b'P', swe.FLG_SIDEREAL)
                cusps = list(cusps_tuple[:12])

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

        occupied_houses = set()
        occupied_star_lords = set()
        planets_deg_map = {}
        planets_lords_map = {}
        planet_occ_map = {}

        for p_name, (p_deg, _) in planets.items():
            h_loc = get_house_for_planet(p_deg, cusps)
            _, sgl, stl, sbl, ssl, sssl = get_kp_lords_5(p_deg)
            occupied_houses.add(h_loc)
            occupied_star_lords.add(stl)
            planets_deg_map[p_name] = p_deg
            planets_lords_map[p_name] = [sgl, stl, sbl, ssl, sssl]
            planet_occ_map[p_name] = h_loc

        houses_list = []
        cusps_lords_list = []
        house_owners = {p: [] for p in planets.keys()}

        for i, c_deg in enumerate(cusps):
            h_label = f"H{i+1}"
            s_name, sgl, stl, sbl, ssl, sssl = get_kp_lords_5(c_deg)
            houses_list.append([h_label, s_name, format_dms_only(c_deg), sgl, stl, sbl, ssl, sssl])
            cusps_lords_list.append([sgl, stl, sbl, ssl, sssl])
            if sgl in house_owners:
                house_owners[sgl].append(h_label)

        planets_list = []
        for p_name, (p_deg, is_retro) in planets.items():
            h_loc = planet_occ_map[p_name]
            s_name = SIGNS[int(norm360(p_deg) // 30)]
            sgl, stl, sbl, ssl, sssl = planets_lords_map[p_name]
            ps_val = "True" if (p_name not in occupied_star_lords) else "-"

            owned = house_owners.get(p_name, [])
            own_u = [h for h in owned if h not in occupied_houses]
            own_t = [h for h in owned if h in occupied_houses]

            display_name = f"{p_name} (R)" if (is_retro and p_name not in ["Ra", "Ke"]) else p_name
            planets_list.append([
                display_name, h_loc, format_dms_only(p_deg), s_name,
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
