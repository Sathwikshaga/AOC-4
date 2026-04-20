import pdfplumber
import json
import os
import logging
import re
from datetime import datetime
from pathlib import Path
from openai import OpenAI
from dotenv import load_dotenv
from config import FOLDER_PATH, OUTPUT_FILE

# Load environment variables from .env file
load_dotenv()

# ---------------------- API KEY ----------------------
api_key = os.getenv("OPENAI_API_KEY")
if not api_key:
    raise ValueError("OPENAI_API_KEY environment variable is not set. Please add it to your .env file.")

client = OpenAI(api_key=api_key)

# ---------------------- GLOBAL COST TRACKER ----------------------
TOTAL_COST_INR = 0

# ---------------------- LOG SETUP ----------------------
base_folder = os.path.dirname(OUTPUT_FILE)
log_main_folder = os.path.join(base_folder, "ProfitandLoss_LLM", "Log")
os.makedirs(log_main_folder, exist_ok=True)

log_file = os.path.join(
    log_main_folder,
    f"log_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
)

logger = logging.getLogger()
logger.setLevel(logging.INFO)

formatter = logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")

file_handler = logging.FileHandler(log_file, encoding="utf-8")
file_handler.setFormatter(formatter)

console_handler = logging.StreamHandler()
console_handler.setFormatter(formatter)

if not logger.handlers:
    logger.addHandler(file_handler)
    logger.addHandler(console_handler)

logging.info("Profit & Loss Extraction Started")

# ---------------------- CLEAN LABEL ----------------------
def clean_label(label):
    label = str(label)
    label = re.sub(r"\[.*?\]", "", label)
    label = re.sub(r"[^a-zA-Z0-9 ]", "", label)
    label = re.sub(r"\s+", " ", label).strip()
    label = "_".join(word.capitalize() for word in label.split())
    return label

# ---------------------- PARSE NUMBER ----------------------
def parse_number(value):
    if value is None:
        return None

    value = str(value).strip()
    value = value.replace(",", "")

    if re.fullmatch(r"\([A-Za-z]+\)", value):
        return None

    if re.match(r"\(\d+(\.\d+)?\)", value):
        return -float(value.replace("(", "").replace(")", ""))

    try:
        return float(value)
    except:
        return None

# ---------------------- COMPANY NAME ----------------------
def extract_company_name(text):
    lines = [line.strip() for line in text.split("\n") if line.strip()]

    for line in lines[:3]:
        match = re.search(
            r"(.+?\b(LIMITED|PRIVATE LIMITED|LTD)\b)",
            line,
            re.IGNORECASE,
        )
        if match:
            return match.group(1).strip()

    return "Unknown"

# ---------------------- CURRENCY ----------------------
def extract_currency(text):
    match = re.search(
        r"(?:₹|\$|rs\.?)?\s*\(?\s*in\s+(lakhs?|crores?|millions?|thousands?)\s*\)?",
        text,
        re.IGNORECASE,
    )
    if match:
        return match.group(0).strip().lower()

    return None

# ---------------------- SECTION HEADER ----------------------
def extract_section_header(text):
    match = re.search(r"\[(\d+)\]\s*\n?\s*([A-Za-z &]+)", text)
    if match:
        return {
            "section_code": match.group(1),
            "section_title": match.group(2).strip(),
        }

    return {"section_code": None, "section_title": None}

# ---------------------- NORMALIZE SIGNS ----------------------
def normalize_signs(data):
    expense_keywords = [
        "expense", "cost", "expenditure",
        "purchase", "consumption", "depreciation"
    ]

    for label, values in data.items():
        label_lower = label.lower()
        is_expense = any(k in label_lower for k in expense_keywords)

        for period, val in values.items():
            parsed = parse_number(val)
            if parsed is None:
                continue

            # KEEP ORIGINAL SIGN
            values[period] = parsed

    return data

# ---------------------- FIX BROKEN ROWS ----------------------
def fix_table_rows(table):
    fixed = []
    prev_label = ""

    for row in table:
        if not row:
            continue

        label = row[0].strip() if row[0] else ""

        if label == "" and prev_label:
            prev_row = fixed[-1]
            for i in range(1, len(row)):
                if row[i]:
                    prev_row[i] = str(prev_row[i]) + " " + str(row[i])
            continue

        prev_label = label
        fixed.append(row)

    return fixed

# ---------------------- VALIDATE P&L TABLE ----------------------
def is_valid_pl_table(table):
    keywords = ["revenue", "income", "expenses", "profit", "tax"]

    text = " ".join(
        str(cell).lower()
        for row in table
        for cell in row if cell
    )

    match_count = sum(1 for k in keywords if k in text)
    return match_count >= 3

# ---------------------- EXTRACT TABLE ----------------------
def extract_selected_table(pdf_path):
    with pdfplumber.open(pdf_path) as pdf:
        for i, page in enumerate(pdf.pages):
            text = page.extract_text() or ""

            if "profit and loss" in text.lower():
                logging.info(f"P&L page detected: {i + 1}")

                tables = page.extract_tables()
                if not tables:
                    continue

                for idx, table in enumerate(tables):
                    if is_valid_pl_table(table):
                        logging.info(
                            f"Valid P&L table found (page {i + 1}, table {idx + 1})"
                        )
                        return fix_table_rows(table)

    return None

# ---------------------- TABLE TO TEXT ----------------------
def table_to_text(table):
    lines = []
    for row in table:
        cleaned = [str(cell).strip() if cell else "" for cell in row]
        lines.append(" | ".join(cleaned))
    return "\n".join(lines)

# ---------------------- TOKEN LOG ----------------------
def log_token_usage(response, filename):
    global TOTAL_COST_INR

    try:
        prompt_tokens = response.usage.prompt_tokens
        completion_tokens = response.usage.completion_tokens

        input_cost_usd = (prompt_tokens / 1000) * 0.00015
        output_cost_usd = (completion_tokens / 1000) * 0.0006

        total_cost_inr = (input_cost_usd + output_cost_usd) * 83
        TOTAL_COST_INR += total_cost_inr

        logging.info(f"{filename} Tokens: {prompt_tokens + completion_tokens}")
        logging.info(f"Cost: ₹{total_cost_inr:.4f}")

    except Exception as e:
        logging.warning(f"Token logging failed: {e}")

# ---------------------- GPT CALL ----------------------
def call_gpt(table_text, filename):
    prompt = f"""
Extract COMPLETE Profit & Loss table.

Return STRICT JSON:

{{
  "periods": ["period1", "period2"],
  "data": {{
    "Label_Name": {{"period1": value, "period2": value}}
  }}
}}

Rules:
- Extract ALL rows
- Keep section headers
- Convert (123) → -123 ONLY if numeric
- Ignore note references like (A), (B)
- Missing → null
- No explanation
- Give Exact Value

TABLE:
{table_text}
"""

    try:
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": prompt}],
            temperature=0,
        )

        log_token_usage(response, filename)

        content = response.choices[0].message.content.strip()
        content = content.replace("```json", "").replace("```", "").strip()

        return json.loads(content)

    except Exception as e:
        logging.error(f"GPT Error in {filename}: {str(e)}", exc_info=True)
        return None

# ---------------------- MAIN ----------------------
pdf_files = [
    os.path.join(root, file)
    for root, _, files in os.walk(FOLDER_PATH)
    for file in files if file.lower().endswith(".pdf")
]

logging.info(f"Total PDF files found: {len(pdf_files)}")

all_results = {}

for pdf_path in pdf_files:
    filename = Path(pdf_path).stem
    logging.info(f"Processing: {filename}")

    try:
        with pdfplumber.open(pdf_path) as pdf:
            full_text = ""
            for p in pdf.pages:
                full_text += (p.extract_text() or "") + "\n"

        lines = [line.strip() for line in full_text.split("\n") if line.strip()]
        first_two_lines = lines[:2]

        company_name = extract_company_name(full_text)
        currency = extract_currency(full_text)
        section_info = extract_section_header(full_text)

        table = extract_selected_table(pdf_path)
        if not table:
            logging.warning(f"No valid P&L table: {filename}")
            continue

        table_text = table_to_text(table)

        result = call_gpt(table_text, filename)
        if not result:
            continue

        cleaned_data = {}
        for k, v in result.get("data", {}).items():
            new_key = clean_label(k)
            cleaned_data[new_key] = v

        cleaned_data = normalize_signs(cleaned_data)
        result["data"] = cleaned_data

        all_results[filename] = {
            "first_two_lines": first_two_lines,
            "company_name": company_name,
            "currency": currency,
            "section_code": section_info["section_code"],
            "section_title": section_info["section_title"],
            **result,
        }

        logging.info(f"Completed: {filename}")

    except Exception as e:
        logging.error(f"Error processing {filename}: {str(e)}", exc_info=True)

# ---------------------- SAVE ----------------------
with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
    json.dump(all_results, f, indent=2)

logging.info(f"Extraction completed: {OUTPUT_FILE}")
logging.info(f"TOTAL COST: ₹{TOTAL_COST_INR:.4f}")
logging.info(f"Log file: {log_file}")