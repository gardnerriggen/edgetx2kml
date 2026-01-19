import csv
import os
import sys
import math
import re
from datetime import datetime

# Geographic Constants for Continental US
US_LAT_MIN, US_LAT_MAX = 24.396308, 49.384358
US_LON_MIN, US_LON_MAX = -125.0, -66.93457

def clean_text(text):
    if not text: return ""
    text = text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('°', 'deg')
    return re.sub(r'[^\x20-\x7E]', '', text)

def haversine(lat1, lon1, lat2, lon2):
    R = 6371.0 
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2)**2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2)**2
    return 2 * R * math.atan2(math.sqrt(a), math.sqrt(1 - a))

def get_speed_color(speed, max_speed):
    if max_speed <= 5: return "ff00ff00"
    ratio = min(speed / max_speed, 1.0)
    r = int(255 * ratio)
    g = int(255 * (1 - ratio))
    return f"ff00{g:02x}{r:02x}"

def get_quarter(date_str):
    try:
        month = int(date_str.split('-')[1])
        return (month - 1) // 3 + 1
    except:
        return None

def parse_iso_time(date_str, time_str):
    try:
        dt_str = f"{date_str} {time_str}"
        dt_obj = datetime.strptime(dt_str.split('.')[0], '%Y-%m-%d %H:%M:%S')
        return dt_obj.isoformat() + 'Z'
    except:
        return None

def process_file(file_path):
    rows_data = []
    stats = {
        'max_alt': 0.0, 'max_spd': 0.0, 'max_pwr': 0, 'min_batt': 99.0, 
        'capa': 0, 'max_dist': 0.0, 'start_time': None, 'end_time': None, 
        'quarter': None, 'flight_date': ""
    }
    
    with open(file_path, mode='r', encoding='utf-8', errors='ignore') as f:
        try:
            sample = f.read(4096)
            f.seek(0)
            dialect = csv.Sniffer().sniff(sample, delimiters=',;')
            reader = csv.DictReader(f, dialect=dialect)
        except:
            f.seek(0)
            reader = csv.DictReader(f)

        start_pos = None
        last_valid_pos = None

        for row in reader:
            if not stats['quarter']:
                date_val = row.get('Date', '')
                stats['quarter'] = get_quarter(date_val)
                stats['flight_date'] = date_val

            gps_raw = row.get('GPS', '').strip()
            if gps_raw and gps_raw != "0.000000 0.000000":
                lat_lon = gps_raw.split(' ')
                if len(lat_lon) >= 2:
                    try:
                        curr_lat, curr_lon = float(lat_lon[0]), float(lat_lon[1])
                    except ValueError:
                        continue

                    # 1. Filter: Continental US Bounding Box
                    if not (US_LAT_MIN <= curr_lat <= US_LAT_MAX and US_LON_MIN <= curr_lon <= US_LON_MAX):
                        continue

                    # 2. Filter: Max distance from origin (50km)
                    if start_pos is None:
                        start_pos = (curr_lat, curr_lon)
                    else:
                        dist_from_start = haversine(start_pos[0], start_pos[1], curr_lat, curr_lon)
                        if dist_from_start > 50.0:
                            continue # Ignore points further than 50km from takeoff

                    # 3. Filter: Movement Jitter (1.5m)
                    if last_valid_pos:
                        if haversine(last_valid_pos[0], last_valid_pos[1], curr_lat, curr_lon) < 0.0015:
                            continue
                    
                    iso_time = parse_iso_time(row.get('Date'), row.get('Time'))
                    if not stats['start_time']: stats['start_time'] = iso_time
                    stats['end_time'] = iso_time

                    spd = float(row.get('GSpd(kmh)', 0) or 0)
                    rows_data.append({'lat': curr_lat, 'lon': curr_lon, 'alt': row.get('Alt(m)', '0'), 'spd': spd})
                    
                    last_valid_pos = (curr_lat, curr_lon)
                    stats['max_spd'] = max(stats['max_spd'], spd)
                    
                    v = lambda k: float(row.get(k, '0').strip() or 0)
                    stats['max_alt'] = max(stats['max_alt'], v('Alt(m)'))
                    stats['max_pwr'] = max(stats['max_pwr'], v('TPWR(mW)'))
                    batt = v('RxBt(V)')
                    if 0 < batt < stats['min_batt']: stats['min_batt'] = batt
                    stats['capa'] = max(stats['capa'], v('Capa(mAh)'))

    if rows_data:
        origin = (rows_data[0]['lat'], rows_data[0]['lon'])
        for pt in rows_data:
            stats['max_dist'] = max(stats['max_dist'], haversine(origin[0], origin[1], pt['lat'], pt['lon']))
            
    return rows_data, stats

def main(root_dir):
    quarters = {
        1: {"name": "Q1_Jan_Mar.kml", "handle": None, "count": 0},
        2: {"name": "Q2_Apr_Jun.kml", "handle": None, "count": 0},
        3: {"name": "Q3_Jul_Sep.kml", "handle": None, "count": 0},
        4: {"name": "Q4_Oct_Dec.kml", "handle": None, "count": 0}
    }

    for q in quarters.values():
        q["handle"] = open(q["name"], 'w', encoding='utf-8')
        q["handle"].write('<?xml version="1.0" encoding="UTF-8"?>\n<kml xmlns="http://www.opengis.net/kml/2.2">\n<Document>\n')
        q["handle"].write(f'  <name>EdgeTX Flights - {q["name"].split(".")[0]}</name>\n')

    for dirpath, _, filenames in os.walk(root_dir):
        if os.path.basename(dirpath).lower() == "tx-logs":
            csv_files = [f for f in filenames if f.lower().endswith('.csv')]
            if not csv_files: continue
            
            for csv_file in sorted(csv_files):
                data, stats = process_file(os.path.join(dirpath, csv_file))
                q_idx = stats.get('quarter')
                
                if not data or q_idx not in quarters:
                    continue
                
                f = quarters[q_idx]["handle"]
                quarters[q_idx]["count"] += 1

                prefix = csv_file.split('-')[0]
                display_name = clean_text(f"{prefix} ({stats['flight_date']})")

                f.write(f'    <Folder>\n      <name>{display_name}</name>\n')
                if stats['start_time']:
                    f.write(f'      <TimeSpan><begin>{stats["start_time"]}</begin><end>{stats["end_time"]}</end></TimeSpan>\n')
                
                f.write(f'''      <LookAt>
        <longitude>{data[0]['lon']}</longitude><latitude>{data[0]['lat']}</latitude>
        <tilt>45</tilt><range>600</range><altitudeMode>relativeToGround</altitudeMode>
      </LookAt>\n''')

                for i in range(len(data) - 1):
                    p1, p2 = data[i], data[i+1]
                    color = get_speed_color(p1['spd'], stats['max_spd'])
                    f.write(f'      <Placemark><Style><LineStyle><color>{color}</color><width>3</width></LineStyle></Style>')
                    f.write(f'<LineString><altitudeMode>relativeToGround</altitudeMode>')
                    f.write(f'<coordinates>{p1["lon"]},{p1["lat"]},{p1["alt"]} {p2["lon"]},{p2["lat"]},{p2["alt"]}</coordinates></LineString></Placemark>\n')

                desc = f"<![CDATA[Max Dist: {stats['max_dist']:.3f} km<br/>Max Alt: {stats['max_alt']:.1f} m]]>"
                f.write(f'      <Placemark><name>Stats: {display_name}</name><description>{desc}</description>')
                f.write(f'<Point><coordinates>{data[0]["lon"]},{data[0]["lat"]},0</coordinates></Point></Placemark>\n')
                f.write('    </Folder>\n')

    for q in quarters.values():
        q["handle"].write('</Document>\n</kml>')
        q["handle"].close()
        print(f"Created {q['name']} with {q['count']} flights.")

if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else ".")
