from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from datetime import datetime, timedelta
import swisseph as swe

app = FastAPI(title="KP Astrology Pro Swiss Ephemeris API")

# Android App నుండి వచ్చే రిక్వెస్ట్‌లను అనుమతించడానికి CORS సెట్టింగ్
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
    date: str       # YYYY-MM-DD
    time: str       # HH:MM:SS (IST)
    ayanamsa_type: str = "KP_NEW"   # "KP_NEW" or "KP_OLD"
    node_type: str = "MEAN"         # "MEAN" or "TRUE"

def norm360(d):
    return d % 360.0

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

    # Level 3: Sub Lord
    sub_lord, sub_start, sub_span, sub_lord_idx = "", 0.0, 0.0, 0
    for i in range(9):
        idx = (star_lord_idx + i) % 9
        span = (DASHA_YEARS[idx] / 120.0) * 800.0
        if rem_nak < sub_start + span or i == 8:
            sub_lord, sub_span, sub_lord_idx = DASHA_LORDS[idx], span, idx
            break
        sub_start += span

    # Level 4: Sub-Sub Lord (SSL)
    rem_sub = rem_nak - sub_start
    ss_lord, ss_start, ss_span, ss_lord_idx = "", 0.0, 0.0, 0
    for i in range(9):
        idx = (sub_lord_idx + i) % 9
        span = (DASHA_YEARS[idx] / 120.0) * sub_span
        if rem_sub < ss_start + span or i == 8:
            ss_lord, ss_span, ss_lord_idx = DASHA_LORDS[idx], span, idx
            break
        ss_start += span

    # Level 5: Sub-Sub-Sub Lord (SSSL)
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
    return {"status": "online", "engine": "Swiss Ephemeris KP Pro"}

@app.post("/calculate")
def calculate_kp(req: ChartRequest):
    try:
        dt_ist = datetime.strptime(f"{req.date} {req.time}", "%Y-%m-%d %H:%M:%S")
        dt_utc = dt_ist - timedelta(hours=5, minutes=30)
        hour_dec = dt_utc.hour + dt_utc.minute / 60.0 + dt_utc.second / 3600.0
        jd_ut = swe.julday(dt_utc.year, dt_utc.month, dt_utc.day, hour_dec)

        # Ayanamsa Selection
        if req.ayanamsa_type == "KP_OLD":
            swe.set_sid_mode(swe.SIDM_KRISHNAMURTI)
        else:
            swe.set_sid_mode(swe.SIDM_KRISHNAMURTI_VP291)

        ayanamsa = swe.get_ayanamsa_ut(jd_ut)
        cusps_tuple, _ = swe.houses_ex(jd_ut, req.lat, req.lon, b'P', swe.FLG_SIDEREAL)
        cusps = list(cusps_tuple[:12])

        flags = swe.FLG_MOSEPH | swe.FLG_SIDEREAL | swe.FLG_SPEED
        rahu_id = swe.TRUE_NODE if req.node_type == "TRUE" else swe.MEAN_NODE

        p_ids = {
            "Su": swe.SUN, "Mo": swe.MOON, "Ma": swe.MARS,
            "Me": swe.MERCURY, "Ju": swe.JUPITER, "Ve": swe.VENUS,
            "Sa": swe.SATURN, "Ra": rahu_id
        }

        planets = {}
        for name, pid in p_ids.items():
            xx, _ = swe.calc_ut(jd_ut, pid, flags)
            planets[name] = (norm360(xx[0]), xx[3] < 0)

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

        rp_list = [
            ["Day Lord", day_lord, "-", "-", "-"],
            ["Moon", mo_sgl, mo_stl, mo_sbl, mo_ssl],
            ["Ascendant", asc_sgl, asc_stl, asc_sbl, asc_ssl],
        ]

        return {
            "ayanamsa": ayanamsa,
            "moon_deg": planets["Mo"][0],
            "rp_data": rp_list,
            "houses_data": houses_list,
            "planets_data": planets_list,
            "planets_deg": planets_deg_map,
            "planets_lords": planets_lords_map,
            "cusps_lords": cusps_lords_list,
        }
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
