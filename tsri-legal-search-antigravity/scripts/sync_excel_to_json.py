import zipfile
import xml.etree.ElementTree as ET
import json
import re
import os

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
EXCEL_PATH = os.path.join(PROJECT_DIR, "docs", "05_ชิ้นงานที่5_ฐานข้อมูลและระบบสืบค้นกฎหมาย_100รายการ.xlsx")
OUT_JSON = os.path.join(PROJECT_DIR, "data", "laws_100.json")
INDEX_HTML = os.path.join(PROJECT_DIR, "index.html")

ARABIC_TO_THAI = str.maketrans("0123456789", "๐๑๒๓๔๕๖๗๘๙")

def to_thai_digits(text):
    if not isinstance(text, str) or not text:
        return ""
    # Keep URLs and specific codes intact
    parts = re.split(r"(https?://[^\s\)\]]+|[A-Z]{2,}(?:-[A-Z0-9]+)+)", text)
    for i in range(0, len(parts), 2):
        parts[i] = re.sub(r"\d+", lambda m: m.group(0).translate(ARABIC_TO_THAI), parts[i])
    return "".join(parts)

def clean_bullet(line):
    line = line.strip()
    if not line:
        return ""
    # Strip any existing bullet-like characters
    line = re.sub(r"^[•\-\*\u2022\u2023\u25E6\u2043\u2219]\s*", "", line).strip()
    return "• " + line

def parse_sections(raw_txt):
    if not isinstance(raw_txt, str) or not raw_txt.strip():
        return "", "", "", ""
        
    lines = [l.strip() for l in raw_txt.split("\n") if l.strip()]
    if not lines:
        return "", "", "", ""
        
    obj_lines = []
    auth_lines = []
    sla_lines = []
    proc_lines = []
    
    mode = "obj"
    
    for l in lines[1:]:
        # Detect Section 1: Authority & Roles
        if any(k in l for k in [
            "ขอบเขตอำนาจหน้าที่", "1.ขอบเขตอำนาจ", "1. ขอบเขตอำนาจ", "๑. ขอบเขตอำนาจ", 
            "หน่วยงาน/ตำแหน่งที่รับผิดชอบ", "หน่วยงาน/ผู้รับผิดชอบ", "ผู้รับผิดชอบหลัก"
        ]):
            mode = "auth"
            continue
            
        # Detect SLA / Critical Timelines
        elif any(k in l for k in [
            "เงื่อนไขเวลาสำคัญ", "เงื่อนไขเวลาวิกฤต", "เงื่อนไขเวลา", 
            "กรอบเวลาตามระเบียบ", "กรอบเวลา", "กรอบระยะเวลา", 
            "sla & triggers", "sla", "อายุความ"
        ]):
            mode = "sla"
            continue
            
        # Detect Section 2-5: Procedures, Criteria, Ratios, Extra Conditions
        elif any(k in l for k in [
            "2. กระบวนการ", "2. [กระบวนการ", "2.กระบวนการ", "๒. กระบวนการ", "ขั้นตอนการปฏิบัติงาน",
            "3. หลักเกณฑ์", "3. [หลักเกณฑ์", "3.หลักเกณฑ์", "๓. หลักเกณฑ์", "เกณฑ์การประเมิน",
            "4. อัตราส่วน", "4. [อัตราส่วน", "4.อัตราส่วน", "๔. อัตราส่วน", "เงื่อนไขการชดใช้",
            "5. เงื่อนไขเพิ่มเติม", "5. [เงื่อนไข", "5.เงื่อนไข", "๕. เงื่อนไข", "บทพ่วงท้าย",
            "การจัดการผลประโยชน์ต่อเนื่อง", "จุดเชื่อมโยงการปฏิบัติงาน"
        ]):
            mode = "proc"
            proc_lines.append(l)
            continue
            
        # Detect Objective markers
        elif "วัตถุประสงค์หลัก:" in l:
            clean = l.replace("วัตถุประสงค์หลัก:", "").strip()
            if clean:
                obj_lines.append(clean)
            mode = "obj"
            continue
        elif "วัตถุประสงค์หลัก" in l:
            mode = "obj"
            continue
            
        clean_l = l.strip()
        if not clean_l:
            continue
            
        if mode == "obj":
            clean_l = re.sub(r"^[•\-\*\u2022\u2023\u25E6\u2043\u2219]\s*", "", clean_l).strip()
            obj_lines.append(clean_l)
        elif mode == "auth":
            auth_lines.append(clean_bullet(clean_l))
        elif mode == "sla":
            sla_lines.append(clean_bullet(clean_l))
        elif mode == "proc":
            proc_lines.append(clean_l)
            
    # Fallback if no sections were classified
    if not obj_lines and not auth_lines and not sla_lines and not proc_lines:
        obj_lines = lines
        
    return (
        to_thai_digits("\n".join(obj_lines).strip()),
        to_thai_digits("\n".join(auth_lines).strip()),
        to_thai_digits("\n".join(sla_lines).strip()),
        to_thai_digits("\n".join(proc_lines).strip())
    )

def extract_full_formal_title(doc_id, raw_txt, fname):
    first_line = raw_txt.split("\n")[0].strip() if raw_txt else ""
    if ":" in first_line:
        candidate = first_line.split(":")[0].strip()
        if any(candidate.startswith(p) for p in ["พระราชบัญญัติ", "ระเบียบ", "ประกาศ", "ข้อบังคับ", "คำสั่ง", "แนวทาง", "คู่มือ", "กระบวนการ", "รายงาน", "แผนภาพ", "เอกสารแนบท้าย"]):
            return to_thai_digits(candidate)
    if not fname:
        fname = doc_id
    if "_" in fname:
        fname = fname.split("_", 1)[1]
    fname = fname.replace("-", " ").replace("พรบ.", "พระราชบัญญัติ")
    return to_thai_digits(fname)

def read_xlsx_rows(xlsx_path):
    with zipfile.ZipFile(xlsx_path, "r") as z:
        # 1. Shared Strings
        strings = []
        if "xl/sharedStrings.xml" in z.namelist():
            sst_tree = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in sst_tree.findall("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}si"):
                text = "".join([t.text or "" for t in si.findall(".//{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t")])
                strings.append(text)
                
        # 2. Sheet 1: ทะเบียนสืบค้น
        sheet1_tree = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
        reg_rows = []
        for r in sheet1_tree.findall("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}sheetData/{http://schemas.openxmlformats.org/spreadsheetml/2006/main}row"):
            cells = {}
            for c in r.findall("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}c"):
                ref = c.attrib.get("r", "")
                v = c.find("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}v")
                val = ""
                if v is not None and v.text is not None:
                    val = strings[int(v.text)] if c.attrib.get("t") == "s" else v.text
                col_letter = re.sub(r"[0-9]", "", ref)
                cells[col_letter] = val
            if cells:
                reg_rows.append(cells)
                
        # 3. Sheet 2: ความสัมพันธ์
        sheet2_tree = ET.fromstring(z.read("xl/worksheets/sheet2.xml"))
        rel_rows = []
        for r in sheet2_tree.findall("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}sheetData/{http://schemas.openxmlformats.org/spreadsheetml/2006/main}row"):
            cells = {}
            for c in r.findall("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}c"):
                ref = c.attrib.get("r", "")
                v = c.find("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}v")
                val = ""
                if v is not None and v.text is not None:
                    val = strings[int(v.text)] if c.attrib.get("t") == "s" else v.text
                col_letter = re.sub(r"[0-9]", "", ref)
                cells[col_letter] = val
            if cells:
                rel_rows.append(cells)
                
    return reg_rows, rel_rows

def main():
    print(f"Reading {EXCEL_PATH} ...")
    reg_rows, rel_rows = read_xlsx_rows(EXCEL_PATH)
    
    # Map relationships
    # Sheet 2 headers: A=รหัสต้นทาง, B=ลักษณะความสัมพันธ์ที่เสนอ, C=รหัสปลายทาง, G=ข้อและหน้าที่ตรวจพบ
    rel_map = {}
    for r in rel_rows[1:]:
        src = r.get("A", "").strip()
        rel_type = r.get("B", "").strip()
        dst = r.get("C", "").strip()
        note = r.get("G", "").strip()
        
        # Handle code aliases in Sheet 2
        if src == "ANN-TSRI-056-2569":
            src = "ANN-TSRI-004-2568"
        if dst == "ANN-TSRI-004-2564":
            dst = "ANN-TSRI-003-2567"
            
        if src and dst:
            rel_map.setdefault(src, []).append(f"{rel_type} → {dst}" + (f" ({note})" if note else ""))
            rel_map.setdefault(dst, []).append(f"ถูกแก้ไข/เชื่อมโยงโดย {src} ({rel_type})" + (f" ({note})" if note else ""))

    # Additional verified cross-references
    extra_pairs = [
        ("ANN-TSRI-008-2569", "ฉบับที่ ๒ กับฉบับหลัก", "ANN-TSRI-005-2564", "ประกาศ สกสว. เรื่อง หลักเกณฑ์และวิธีการลาของพนักงานและลูกจ้าง"),
        ("ANN-TSRI-004-2568", "ฉบับที่ ๒ กับฉบับหลัก", "ANN-TSRI-003-2567", "ประกาศ สกสว. เรื่อง นโยบายและแนวทางการปฏิบัติงานจากเหตุการณ์แผ่นดินไหว"),
    ]
    for src, rel_type, dst, note in extra_pairs:
        if not any(dst in x for x in rel_map.get(src, [])):
            rel_map.setdefault(src, []).append(f"{rel_type} → {dst}" + (f" ({note})" if note else ""))
        if not any(src in x for x in rel_map.get(dst, [])):
            rel_map.setdefault(dst, []).append(f"ถูกแก้ไข/เชื่อมโยงโดย {src} ({rel_type})" + (f" ({note})" if note else ""))
            
    org_map = {
        "NSC": "สภานโยบายฯ",
        "CSRP": "กสว.",
        "SRI": "พ.ร.บ.ส่งเสริม ววน.",
        "BOARD": "อนก.สกสว.",
        "TSRI": "สกสว.",
        "REL": "กฎหมายกลาง/เฉพาะ",
        "PROJ": "โครงการวิจัย"
    }
    
    items = []
    # Sheet 1:
    # A=รหัสที่พบบนไฟล์, B=ประเภท, C=หน้าที่/หมวดค้นเบื้องต้น, D=กิจกรรม/เรื่องสำหรับค้น,
    # E=บทบาทของเอกสาร, F=ตำแหน่งที่ใช้จำแนก, G=ข้อความที่อ่านและสกัดได้จากต้นทาง,
    # H=โฟลเดอร์ปัจจุบัน, I=ชื่อไฟล์, J=ลิงค์เปิดเอกสาร, N=ขอบเขตเนื้อหา 4.1.1
    for idx, r in enumerate(reg_rows[1:]):
        doc_id = r.get("A", "").strip()
        if not doc_id:
            continue
        doc_type = r.get("B", "").strip()
        cat_func = r.get("C", "").strip()
        source_loc = to_thai_digits(r.get("F", "").strip())
        raw_txt = r.get("G", "").strip()
        fname = r.get("I", "").strip()
        link = r.get("J", "").strip()
        level = r.get("N", "").strip()
        
        parts_id = doc_id.split("-")
        org_code = parts_id[1] if len(parts_id) >= 2 else ""
        org_name = org_map.get(org_code, org_code)
        
        cluster_guess = "B1 โครงสร้างและธรรมาภิบาล"
        if "กองทุน" in cat_func or "งบประมาณ" in cat_func:
            cluster_guess = "A2–A3 งบประมาณและพัฒนากองทุน"
        elif "ใช้ประโยชน์" in cat_func:
            cluster_guess = "A4 ความร่วมมือและการใช้ประโยชน์"
        elif "ส่งเสริมการวิจัย" in cat_func:
            cluster_guess = "A1–A5 นโยบาย แผน และติดตามผล"
        elif "บุคลากร" in cat_func:
            cluster_guess = "B2 การบริหารบุคลากร"
        elif "การเงิน" in cat_func or "พัสดุ" in cat_func:
            cluster_guess = "B3 การเงินสำนักงานและพัสดุ"
        elif "จริยธรรม" in cat_func or "ประเมินผล" in cat_func:
            cluster_guess = "B4 ตรวจสอบ จริยธรรม และรายงาน"
            
        obj_s, auth_s, sla_s, proc_s = parse_sections(raw_txt)
        title = extract_full_formal_title(doc_id, raw_txt, fname)
        
        item = {
            "id": f"R{idx+2:03d}",
            "code": doc_id,
            "type": doc_type,
            "org": org_name,
            "level": level,
            "cluster": cluster_guess,
            "cat": cat_func,
            "title": title,
            "source": source_loc,
            "rel": to_thai_digits(" | ".join(rel_map.get(doc_id, ["ฉบับหลัก / เอกสารเดี่ยว"]))),
            "obj": obj_s,
            "auth": auth_s,
            "sla": sla_s,
            "proc": proc_s,
            "link": link
        }
        items.append(item)
        
    os.makedirs(os.path.dirname(OUT_JSON), exist_ok=True)
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)
    print(f"✅ Successfully exported {len(items)} items to {OUT_JSON}")
    
    # Update EMBEDDED_DATA in index.html safely without regex backslash unescaping
    if os.path.exists(INDEX_HTML):
        with open(INDEX_HTML, "r", encoding="utf-8") as f:
            html_content = f.read()
            
        json_str = json.dumps(items, ensure_ascii=False)
        tag_start = "const EMBEDDED_DATA = ["
        tag_end = "];"
        
        start_idx = html_content.find(tag_start)
        if start_idx != -1:
            end_idx = html_content.find(tag_end, start_idx)
            if end_idx != -1:
                end_idx += len(tag_end)
                updated_html = html_content[:start_idx] + f"const EMBEDDED_DATA = {json_str};" + html_content[end_idx:]
                with open(INDEX_HTML, "w", encoding="utf-8") as f:
                    f.write(updated_html)
                print(f"✅ Successfully updated EMBEDDED_DATA in {INDEX_HTML}")
            else:
                print("⚠️ Could not find end of EMBEDDED_DATA array in index.html")
        else:
            print("⚠️ Could not find const EMBEDDED_DATA pattern in index.html")

if __name__ == "__main__":
    main()
