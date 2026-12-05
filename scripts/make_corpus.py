"""Generate the synthetic DOCX SOP (the only binary corpus file)."""
import docx
from pathlib import Path
d = docx.Document()
d.add_heading("Anticoagulation Monitoring SOP (DOC-SOP-008)", 0)
d.add_heading("Section 1. Laboratory Monitoring", 1)
d.add_paragraph("Warfarin requires monitoring with prothrombin time (CPT 85610).")
d.add_paragraph("Warfarin is governed by SOP-ANTICOAG-MON.")
d.add_paragraph("Rivaroxaban requires monitoring with serum creatinine (CPT 82565).")
d.add_paragraph("Apixaban requires monitoring with serum creatinine (CPT 82565).")
d.add_heading("Section 2. Escalation", 1)
d.add_paragraph("Clinicians must escalate INR results outside the target range to the anticoagulation clinic. This SOP does not authorize dose changes.")
out = Path(__file__).resolve().parents[1] / "data/raw/_shared/anticoag_monitoring_sop.docx"
d.save(out); print("wrote", out)
