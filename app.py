import os
import json
import re
from typing import Dict, List, Optional, Any

import streamlit as st
import requests

# ---------- App Config ----------
st.set_page_config(page_title="AI Diagnostic Assistant", layout="centered")

# ---------- Header ----------
st.markdown(
    """
# 🔬 AI Diagnostic Assistant  
**Sant Parmanand Hospital**  
_Supervised by Dr. Ankit Jain_  
_Built by Principal Researcher **Govind Sharma**, M.Sc. AI in Medicine (2024–26), DPSRU_
---
"""
)

st.markdown("## 🧪 Enter Your Lab Test Results")

# ---------- Helpers ----------
def parse_float(val: str) -> Optional[float]:
    if val is None:
        return None
    try:
        return float(str(val).strip().replace(",", ""))
    except Exception:
        return None

def parse_int(val: str) -> Optional[int]:
    if val is None:
        return None
    try:
        return int(str(val).strip().replace(",", ""))
    except Exception:
        return None

def rbc_urine_is_high(rbc_text: str) -> bool:
    """
    Determine if RBC in urine is concerning.
    Heuristic:
      - If a numeric range like '0-2', take max bound.
      - If any number >= 3 per hpf, flag.
      - Words like 'many', 'packed', 'TNTC' flag.
    """
    if not rbc_text:
        return False
    t = rbc_text.lower().strip()

    # textual cues
    if any(word in t for word in ["many", "packed", "tntc", "too numerous", "numerous"]):
        return True

    # try "a-b" pattern first
    m = re.search(r"(\d+)\s*-\s*(\d+)", t)
    if m:
        lo, hi = int(m.group(1)), int(m.group(2))
        return hi >= 3

    # otherwise collect all integers and check the max
    nums = [int(n) for n in re.findall(r"\d+", t)]
    if nums:
        return max(nums) >= 3

    return False

def protein_present(value: str) -> bool:
    """
    Consider 'Present', '+', '++', 'trace', 'positive' as present.
    """
    if not value:
        return False
    v = value.strip().lower()
    return v in {"present", "trace", "positive"} or set(v) <= {"+", " "}

def get_api_key() -> Optional[str]:
    """
    Prefer environment variable. Only look at st.secrets if env is missing.
    This avoids Streamlit's 'No secrets file found' warning.
    """
    key = os.getenv("GROQ_API_KEY")
    if key:
        return key
    try:
        # Only attempt secrets if present; .get avoids KeyError
        if hasattr(st, "secrets"):
            return st.secrets.get("GROQ_API_KEY")
    except FileNotFoundError:
        return None
    return None

# Fetch once at import time so it's available everywhere
api_key = get_api_key()
# Optional (for local testing): show boolean only
st.write("Loaded API key:", bool(api_key))

# ---------- Risk rules ----------
def get_risks(data: Dict[str, Any]) -> List[str]:
    """
    Evaluate simple, clinician-friendly thresholds.
    Note: Ranges are adult-general; individual labs may vary.
    """
    risks: List[str] = []

    def gt(key: str, thr: float) -> bool:
        v = data.get(key)
        return v is not None and v > thr

    def gte(key: str, thr: float) -> bool:
        v = data.get(key)
        return v is not None and v >= thr

    def lt(key: str, thr: float) -> bool:
        v = data.get(key)
        return v is not None and v < thr

    def between(key: str, lo: float, hi: float) -> bool:
        v = data.get(key)
        return v is not None and lo <= v <= hi

    # CBC / Hematology
    if lt("Hemoglobin", 12): risks.append("Low Hemoglobin – anemia risk")
    if gt("WBC", 11000): risks.append("High WBC – infection/inflammation risk")
    if lt("Platelets", 150000): risks.append("Low Platelets – bleeding risk")
    # RBC Count (million/µL): general adult range ~4.2–6.0
    if lt("RBC Count", 4.2): risks.append("Low RBC Count – anemia risk")
    if gt("RBC Count", 6.0): risks.append("High RBC Count – dehydration/polycythemia risk")
    # Hematocrit (%): general adult range ~36–50
    if lt("Hematocrit", 36): risks.append("Low Hematocrit – anemia/volume expansion")
    if gt("Hematocrit", 50): risks.append("High Hematocrit – dehydration/polycythemia risk")

    # Lipids
    if gt("LDL", 160): risks.append("High LDL – cardiovascular risk")
    if lt("HDL", 40): risks.append("Low HDL – atherogenic profile")
    if gt("Triglycerides", 150): risks.append("High Triglycerides – metabolic risk")
    if gt("Total Cholesterol", 200): risks.append("High Total Cholesterol – hypercholesterolemia risk")

    # Thyroid
    if gt("TSH", 5): risks.append("High TSH – hypothyroidism risk")
    if lt("TSH", 0.3): risks.append("Low TSH – hyperthyroidism risk")

    # Liver (LFT)
    if gt("ALT", 55): risks.append("High ALT – liver injury risk")
    if gt("AST", 45): risks.append("High AST – hepatocellular or muscle injury")
    if gt("Alkaline Phosphatase", 120): risks.append("High Alkaline Phosphatase – cholestasis/bone turnover")
    if gt("Bilirubin", 1.2): risks.append("High Bilirubin – jaundice/cholestasis risk")
    if lt("Total Protein", 6.0): risks.append("Low Total Protein – malnutrition/liver/kidney loss")
    if lt("Albumin", 3.5): risks.append("Low Albumin – chronic liver disease/nephrotic loss/malnutrition")

    # Renal & metabolic
    if gt("Creatinine", 1.3): risks.append("High Creatinine – reduced kidney function")
    if gt("Blood Urea", 40): risks.append("High Blood Urea – renal dysfunction/dehydration")
    if gt("Uric Acid", 7): risks.append("High Uric Acid – gout/nephrolithiasis risk")

    # Glucose (Random Blood Sugar)
    if gt("Random Blood Sugar", 200):
        risks.append("High Random Blood Sugar – diabetes likely (random ≥ 200 mg/dL)")
    elif between("Random Blood Sugar", 140, 199):
        risks.append("Elevated Random Blood Sugar – possible prediabetes (140–199 mg/dL)")

    # Urine analysis
    if protein_present(str(data.get("Protein", "") or "")):
        risks.append("Protein in urine – possible kidney disease")
    if rbc_urine_is_high(str(data.get("RBC", "") or "")):
        risks.append("RBCs in urine – infection, stones, or bleeding risk")

    return risks

# ---------- Input Form ----------
with st.form("lab_form"):
    col1, col2 = st.columns(2)

    # LEFT column
    with col1:
        # CBC core
        hemoglobin = st.text_input("Hemoglobin (g/dL)", placeholder="e.g., 13.5")
        wbc = st.text_input("WBC (/µL)", placeholder="e.g., 8500")
        rbc_count = st.text_input("RBC Count (million/µL)", placeholder="e.g., 4.8")
        hematocrit = st.text_input("Hematocrit (%)", placeholder="e.g., 42")
        platelets = st.text_input("Platelets (/µL)", placeholder="e.g., 250000")

        # Glucose
        random_glucose = st.text_input("Random Blood Sugar (mg/dL)", placeholder="e.g., 110")

        # Lipids
        ldl = st.text_input("LDL Cholesterol (mg/dL)", placeholder="e.g., 140")
        hdl = st.text_input("HDL Cholesterol (mg/dL)", placeholder="e.g., 45")
        triglycerides = st.text_input("Triglycerides (mg/dL)", placeholder="e.g., 160")
        total_cholesterol = st.text_input("Total Cholesterol (mg/dL)", placeholder="e.g., 190")

    # RIGHT column
    with col2:
        # Thyroid
        tsh = st.text_input("TSH (µIU/mL)", placeholder="e.g., 2.3")
        t3 = st.text_input("T3 (ng/mL)", placeholder="e.g., 1.1")
        t4 = st.text_input("T4 (µg/dL)", placeholder="e.g., 7.5")

        # LFT panel
        alt = st.text_input("ALT (U/L)", placeholder="e.g., 28")
        ast = st.text_input("AST (U/L)", placeholder="e.g., 30")
        alk_phos = st.text_input("Alkaline Phosphatase (U/L)", placeholder="e.g., 100")
        bilirubin = st.text_input("Total Bilirubin (mg/dL)", placeholder="e.g., 0.9")
        total_protein = st.text_input("Total Protein (g/dL)", placeholder="e.g., 7.0")
        albumin = st.text_input("Albumin (g/dL)", placeholder="e.g., 4.0")

        # Renal & others
        blood_urea = st.text_input("Blood Urea (mg/dL)", placeholder="e.g., 32")
        creatinine = st.text_input("Serum Creatinine (mg/dL)", placeholder="e.g., 1.1")
        uric_acid = st.text_input("Uric Acid (mg/dL)", placeholder="e.g., 6.5")

        # Urine analysis
        protein = st.selectbox("Protein in Urine", ["", "Present", "Absent", "Trace", "+", "++"])
        rbc = st.text_input("RBC in Urine (e.g., 0-1/hpf)", placeholder="e.g., 0-1/hpf")

    submitted = st.form_submit_button("🔍 Analyze Report")

# ---------- On Submit ----------
if submitted:
    inputs: Dict[str, Any] = {
        # CBC
        "Hemoglobin": parse_float(hemoglobin),
        "WBC": parse_int(wbc),
        "RBC Count": parse_float(rbc_count),
        "Hematocrit": parse_float(hematocrit),
        "Platelets": parse_int(platelets),

        # Glucose
        "Random Blood Sugar": parse_float(random_glucose),

        # Lipids
        "LDL": parse_float(ldl),
        "HDL": parse_float(hdl),
        "Triglycerides": parse_float(triglycerides),
        "Total Cholesterol": parse_float(total_cholesterol),

        # Thyroid
        "TSH": parse_float(tsh),
        "T3": parse_float(t3),
        "T4": parse_float(t4),

        # LFT
        "ALT": parse_float(alt),
        "AST": parse_float(ast),
        "Alkaline Phosphatase": parse_float(alk_phos),
        "Bilirubin": parse_float(bilirubin),
        "Total Protein": parse_float(total_protein),
        "Albumin": parse_float(albumin),

        # Renal & others
        "Blood Urea": parse_float(blood_urea),
        "Creatinine": parse_float(creatinine),
        "Uric Acid": parse_float(uric_acid),

        # Urine
        "Protein": protein,
        "RBC": rbc,
    }

    # Ensure at least one numeric value is provided to avoid empty context
    has_any_value = any(v is not None for k, v in inputs.items() if k not in ("Protein", "RBC"))
    if not has_any_value and not inputs["Protein"] and not inputs["RBC"]:
        st.warning("Please enter at least one lab value before analyzing.")
        st.stop()

    risks = get_risks(inputs)

    if risks:
        st.markdown("#### ⚠️ Detected Risk Flags")
        st.write(" | ".join([f"`{r}`" for r in risks]))
    else:
        st.markdown("#### ✅ No immediate rule-based red flags detected (based on entered values)")

    st.markdown("### 📊 AI-Powered Analysis")
    with st.spinner("Analyzing with clinical reasoning..."):
        # Build prompt
        prompt = (
            "A patient has submitted the following lab results in JSON form.\n\n"
            f"{json.dumps(inputs, indent=2)}\n\n"
            "Risk flags (simple rules):\n"
            f"{json.dumps(risks, indent=2)}\n\n"
            "Please provide a structured report with the sections:\n"
            "1) Abnormal Test Values – explain in plain language.\n"
            "2) Risk Assessment – likely conditions to consider.\n"
            "3) Probable Differential Diagnoses.\n"
            "4) Likely Symptoms the patient may have.\n"
            "5) Next Steps (what to do in the next 24–72 hours) – investigation & lifestyle.\n"
            "Use concise, clinical tone, bullet points where helpful. Avoid alarming language. "
            "If inputs are insufficient, state what is missing and what to recheck."
        )

        if not api_key:
            st.error("GROQ_API_KEY not found. Add it to `.streamlit/secrets.toml` or set an environment variable.")
            st.info(
                "Example `.streamlit/secrets.toml`:\n\n"
                "GROQ_API_KEY = \"gsk_xxx_your_key_here\""
            )
            st.stop()

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        data = {
            "model": "llama-3.3-70b-versatile",
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.5,
        }

        try:
            resp = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers=headers,
                json=data,
                timeout=45,
            )
        except requests.Timeout:
            st.error("❌ The AI request timed out. Please try again.")
            st.stop()
        except requests.RequestException as e:
            st.error(f"❌ Network error: {e}")
            st.stop()

        if resp.status_code == 200:
            try:
                reply = resp.json()["choices"][0]["message"]["content"]
            except Exception:
                st.error("❌ Unexpected AI response format.")
                st.json(resp.json())
                st.stop()

            st.markdown("### 🩺 Diagnosis Report")
            st.markdown(reply)
        else:
            # Show helpful diagnostics without revealing secrets
            try:
                err = resp.json()
            except Exception:
                err = {"status_code": resp.status_code, "text": resp.text[:400]}
            st.error("❌ Failed to get diagnosis from AI.")
            st.json(err)

    st.caption(
        "⚕️ **Clinical Notice:** This tool does not provide a medical diagnosis. "
        "Always correlate with clinical context and consult a licensed physician."
    )
