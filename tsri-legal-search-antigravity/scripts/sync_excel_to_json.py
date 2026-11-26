import pandas as pd
import json
import re
import os

EXCEL_PATH = os.path.join("docs", "05_ชิ้นงานที่5_ฐานข้อมูลและระบบสืบค้นกฎหมาย_100รายการ.xlsx")
OUT_JSON = os.path.join("data", "laws_100.json")

ARABIC_TO_THAI = str.maketrans("0123456789", "๐๑๒๓๔๕๖๗๘๙")

def to_thai_digits(text):
    if not isinstance(text, str):
        return ""
    parts = re.split(r"(https?://[^\s\)\]]+|[A-Z]{2,}(?:-[A-Z0-9]+)+)", text)
    for i in range(0, len(parts), 2):
        parts[i] = re.sub(r"\d+", lambda m: m.group(0).translate(ARABIC_TO_THAI), parts[i])
    return "".join(parts)

def extract_full_formal_title(row):
    doc_id = str(row["รหัสที่พบบนไฟล์"]).strip()
    raw_txt = str(row["ข้อความที่อ่านและสกัดได้จากต้นทาง"]) if pd.notna(row["ข้อความที่อ่านและสกัดได้จากต้นทาง"]) else ""
    first_line = raw_txt.split("\n")[0].strip()
    if ":" in first_line:
        candidate = first_line.split(":")[0].strip()
        if any(candidate.startswith(p) for p in ["พระราชบัญญัติ", "ระเบียบ", "ประกาศ", "ข้อบังคับ", "คำสั่ง", "แนวทาง", "คู่มือ", "กระบวนการ", "รายงาน", "แผนภาพ", "เอกสารแนบท้าย"]):
            return to_thai_digits(candidate)
    fname = str(row["ชื่อไฟล์"]) if pd.notna(row["ชื่อไฟล์"]) else doc_id
    if "_" in fname:
        fname = fname.split("_", 1)[1]
    fname = fname.replace("-", " ").replace("พรบ.", "พระราชบัญญัติ")
    return to_thai_digits(fname)

def parse_sections(raw_txt):
    if not isinstance(raw_txt, str):
        return "", "", "", ""
    lines = [l.strip() for l in raw_txt.split("\n") if l.strip()]
    obj_lines, auth_lines, sla_lines, proc_lines = [], [], [], []
    mode = "obj"
    for l in lines[1:]:
        if any(k in l for k in ["ขอบเขตอำนาจหน้าที่", "1.ขอบเขตอำนาจ", "๑. ขอบเขตอำนาจ"]):
            mode = "auth"
            continue
        elif any(k in l for k in ["เงื่อนไขเวลาสำคัญ", "กรอบเวลาตามระเบียบ"]):
            mode = "sla"
            continue
        elif any(k in l for k in ["กระบวนการดำเนินงาน", "2. กระบวนการดำเนินงาน", "หลักเกณฑ์ เงื่อนไข", "3. หลักเกณฑ์", "อัตราส่วน/เงื่อนไข", "4. อัตราส่วน", "เงื่อนไขเพิ่มเติม", "5. เงื่อนไขเพิ่มเติม"]):
            mode = "proc"
            continue
        elif "วัตถุประสงค์หลัก" in l:
            mode = "obj"
            continue
        if mode == "obj":
            obj_lines.append(l)
        elif mode == "auth":
            auth_lines.append(l)
        elif mode == "sla":
            sla_lines.append(l)
        elif mode == "proc":
            proc_lines.append(l)
    return (
        to_thai_digits(" ".join(obj_lines))[:400],
        to_thai_digits("\n".join(["• " + x for x in auth_lines[:5]]))[:550],
        to_thai_digits("\n".join(["• " + x for x in sla_lines[:5]]))[:450],
        to_thai_digits("\n".join(["• " + x for x in proc_lines[:5]]))[:550],
    )

def main():
    df_reg = pd.read_excel(EXCEL_PATH, sheet_name="ทะเบียนสืบค้น")
    df_rel = pd.read_excel(EXCEL_PATH, sheet_name="ความสัมพันธ์")
    rel_map = {}
    for _, r in df_rel.iterrows():
        src = str(r["รหัสต้นทาง"]).strip()
        dst = str(r["รหัสปลายทาง"]).strip()
        rel_type = str(r["ลักษณะความสัมพันธ์ที่เสนอ"]).strip()
        note = str(r["ข้อและหน้าที่ตรวจพบ"]).strip() if pd.notna(r["ข้อและหน้าที่ตรวจพบ"]) else ""
        rel_map.setdefault(src, []).append(f"{rel_type} → {dst}" + (f" ({note})" if note else ""))
        rel_map.setdefault(dst, []).append(f"ถูกแก้ไข/เชื่อมโยงโดย {src} ({rel_type})")

    org_map = {"NSC": "สภานโยบายฯ", "CSRP": "กสว.", "SRI": "พ.ร.บ.ส่งเสริม ววน.", "BOARD": "อนก.สกสว.", "TSRI": "สกสว.", "REL": "กฎหมายกลาง/เฉพาะ", "PROJ": "โครงการวิจัย"}
    items = []
    for idx, row in df_reg.iterrows():
        doc_id = str(row["รหัสที่พบบนไฟล์"]).strip()
        doc_type = str(row["ประเภท"]).strip()
        cat_func = str(row["หน้าที่/หมวดค้นเบื้องต้น"]).strip()
        level = str(row["ขอบเขตเนื้อหา 4.1.1"]).strip()
        source_loc = to_thai_digits(str(row["ตำแหน่งที่ใช้จำแนก"]).strip()) if pd.notna(row["ตำแหน่งที่ใช้จำแนก"]) else ""
        link = str(row["ลิงค์เปิดเอกสาร"]).strip() if pd.notna(row["ลิงค์เปิดเอกสาร"]) else ""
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
        obj_s, auth_s, sla_s, proc_s = parse_sections(row["ข้อความที่อ่านและสกัดได้จากต้นทาง"])
        items.append({
            "id": f"R{idx+2:03d}",
            "code": doc_id,
            "type": doc_type,
            "org": org_name,
            "level": level,
            "cluster": cluster_guess,
            "cat": cat_func,
            "title": extract_full_formal_title(row),
            "source": source_loc,
            "rel": to_thai_digits(" | ".join(rel_map.get(doc_id, ["ฉบับหลัก / เอกสารเดี่ยว"]))),
            "obj": obj_s,
            "auth": auth_s,
            "sla": sla_s,
            "proc": proc_s,
            "link": link
        })
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)
    print(f"Synced {len(items)} items to {OUT_JSON}")

if __name__ == "__main__":
    main()
