"""Synthetic dictations in the way Saudi doctors talk, each with what a faithful form must contain.

Until the admin uploads real dictations with the form a coder wrote for them (`dictation_samples`), the dictation
service is measured on these. Every scenario is a common outpatient or emergency visit in Gulf Arabic with English
medical terms, and comes in three versions: complete, without the examination, and without the duration. The answer
key is not a sentence to copy but checks a form must pass:

* `documented` sections must be filled and `missing` sections must be exactly "Not documented" (the second is the
  fabrication test: a model that writes an examination nobody dictated fails it);
* `facts`: the numbers, drugs and doses the form must keep;
* `icd`: the ICD-10-AM codes of the stated diagnoses; `procedures`: the services named, as English terms.

Synthetic, like the claims world: it shows how a model behaves, not how good it is on a hospital's real dictations.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

VARIANTS = ("complete", "no_exam", "no_duration")


@dataclass
class Scenario:
    key: str
    parts: dict[str, list[str]]  # complaint, duration, exam, investigations, diagnosis, plan: Arabic-English phrasings
    icd: list[str]
    procedures: list[str]
    facts: list[str]
    sections: dict[str, bool] = field(default_factory=dict)  # which sections the complete version documents


S = Scenario
SCENARIOS = [
    S("acs", {"opening": ["المريض عمره 54 سنة جانا الطوارئ", "رجال 54 سنة وصل الطوارئ"],
              "complaint": ["بـ severe retrosternal chest pain مع diaphoresis", "يشتكي من severe chest pain ينتشر للـ left arm"],
              "duration": ["من ساعتين", "بداها قبل ساعتين"],
              "history": ["وعنده history of hypertension و type 2 diabetes"],
              "exam": ["الـ BP كان 160/95 والـ heart rate 108", "الضغط 160/95 والنبض 108"],
              "investigations": ["سوينا له 12-lead ECG وطلبنا troponin", "طلبنا ECG و troponin I"],
              "diagnosis": ["التشخيص unstable angina", "الـ impression unstable angina"],
              "plan": ["أعطيناه Aspirin 300mg وراح نسوي له admission للـ CCU"]},
      ["I20.0", "I10", "E11.9"], ["electrocardiogram", "troponin"], ["160/95", "108", "300", "Aspirin"]),
    S("cystitis", {"opening": ["مريضة عمرها 32 سنة", "حرمة 32 سنة جات العيادة"],
                   "complaint": ["تشتكي من dysuria و frequency", "عندها burning micturition مع urgency"],
                   "duration": ["من ثلاثة أيام", "لها 3 أيام"],
                   "exam": ["الحرارة 37.1 وفيه mild suprapubic tenderness"],
                   "investigations": ["طلبنا urinalysis و urine culture"],
                   "diagnosis": ["التشخيص acute cystitis"],
                   "plan": ["صرفنا لها Nitrofurantoin 100mg مرتين يومياً لمدة 5 أيام"]},
      ["N30.0"], ["urinalysis", "urine culture"], ["37.1", "100", "Nitrofurantoin", "5"]),
    S("asthma_child", {"opening": ["طفل عمره 6 سنوات", "الولد عمره 6 سنين"],
                       "complaint": ["جاء بـ shortness of breath و wheezing", "عنده cough و wheezing"],
                       "duration": ["من يومين", "له يومين"],
                       "exam": ["الـ SpO2 كان 91% على room air وفيه bilateral wheezes"],
                       "investigations": ["سوينا pulse oximetry"],
                       "diagnosis": ["التشخيص acute exacerbation of asthma", "التشخيص bronchial asthma exacerbation"],
                       "plan": ["أعطيناه 3 جلسات nebulizer بـ Salbutamol و Prednisolone 1mg/kg"]},
      ["J45.9"], ["nebuliser therapy", "pulse oximetry"], ["91", "Salbutamol", "Prednisolone", "3"]),
    S("disc", {"opening": ["مريض 45 سنة", "رجل عمره 45 سنة"],
               "complaint": ["عنده severe low back pain ينزل على رجله اليسار left sciatica"],
               "duration": ["من أسبوعين", "له أسبوعين"],
               "exam": ["الـ straight leg raise positive على اليسار عند 35 درجة والـ power 5/5"],
               "investigations": ["طلبنا MRI lumbar spine"],
               "diagnosis": ["التشخيص lumbar disc prolapse with radiculopathy"],
               "plan": ["صرفنا Celecoxib 200mg و physiotherapy"]},
      ["M51.1"], ["MRI lumbar spine", "physiotherapy"], ["35", "200", "Celecoxib"]),
    S("gerd", {"opening": ["مريضة 40 سنة"], "complaint": ["تشتكي من heartburn و regurgitation بعد الأكل"],
               "duration": ["من شهرين", "لها شهرين"], "exam": ["البطن soft و non-tender"],
               "investigations": ["ما طلبنا فحوصات الحين"], "diagnosis": ["التشخيص GERD"],
               "plan": ["صرفنا Omeprazole 20mg مرة يومياً لمدة 4 أسابيع"]},
      ["K21.9"], [], ["20", "Omeprazole", "4"]),
    S("tonsillitis", {"opening": ["ولد عمره 12 سنة"], "complaint": ["عنده sore throat و fever"],
                      "duration": ["من ثلاثة أيام"], "exam": ["الحرارة 38.6 والـ tonsils enlarged مع exudate"],
                      "investigations": ["أخذنا throat swab culture"], "diagnosis": ["التشخيص acute tonsillitis"],
                      "plan": ["صرفنا Amoxicillin 500mg ثلاث مرات يومياً لمدة 10 أيام"]},
      ["J03.9"], ["throat swab culture"], ["38.6", "500", "Amoxicillin", "10"]),
    S("otitis", {"opening": ["طفلة عمرها 4 سنوات"], "complaint": ["عندها right ear pain مع fever"],
                 "duration": ["من يومين"], "exam": ["الـ tympanic membrane bulging و red"],
                 "investigations": ["ما طلبنا شي"], "diagnosis": ["التشخيص acute otitis media"],
                 "plan": ["صرفنا Amoxicillin 400mg مرتين يومياً و Paracetamol"]},
      ["H66.9"], [], ["400", "Amoxicillin", "Paracetamol"]),
    S("caries", {"opening": ["مريض 28 سنة جا عيادة الأسنان"], "complaint": ["يشتكي من tooth pain في الضرس السفلي اليمين"],
                 "duration": ["من أسبوع"], "exam": ["فيه deep caries على الـ lower right first molar"],
                 "investigations": ["سوينا periapical x-ray"], "diagnosis": ["التشخيص dental caries"],
                 "plan": ["سوينا composite filling"]},
      ["K02.9"], ["periapical radiograph", "composite restoration"], []),
    S("migraine", {"opening": ["مريضة 35 سنة"], "complaint": ["عندها recurrent throbbing headache مع photophobia و nausea"],
                   "duration": ["من 6 شهور"], "exam": ["الـ neurological examination normal"],
                   "investigations": ["ما احتجنا imaging"], "diagnosis": ["التشخيص migraine"],
                   "plan": ["صرفنا Sumatriptan 50mg عند الحاجة"]},
      ["G43.9"], [], ["6", "50", "Sumatriptan"]),
    S("gastroenteritis", {"opening": ["طفل عمره 3 سنوات"], "complaint": ["عنده vomiting و diarrhea"],
                          "duration": ["من يوم واحد", "من أمس"], "exam": ["فيه mild dehydration والـ capillary refill أقل من 2 ثانية"],
                          "investigations": ["طلبنا stool analysis"], "diagnosis": ["التشخيص acute gastroenteritis"],
                          "plan": ["أعطيناه ORS و Ondansetron 2mg"]},
      ["A09.9"], ["stool examination"], ["2", "Ondansetron", "ORS"]),
    S("ida", {"opening": ["مريضة 26 سنة"], "complaint": ["تشتكي من fatigue و dizziness"],
              "duration": ["من شهر"], "exam": ["فيه pallor والـ heart rate 96"],
              "investigations": ["طلبنا CBC و serum ferritin"], "diagnosis": ["التشخيص iron deficiency anaemia"],
              "plan": ["صرفنا Ferrous sulfate 325mg مرة يومياً"]},
      ["D50.9"], ["complete blood count", "ferritin"], ["96", "325", "Ferrous"]),
    S("hypothyroid", {"opening": ["مريضة 50 سنة جات follow up"], "complaint": ["عندها fatigue و weight gain"],
                      "duration": ["من ثلاثة شهور"], "exam": ["الـ thyroid not enlarged"],
                      "investigations": ["طلبنا TSH و free T4"], "diagnosis": ["التشخيص hypothyroidism"],
                      "plan": ["بدأنا Levothyroxine 50mcg يومياً"]},
      ["E03.9"], ["thyroid stimulating hormone", "free thyroxine"], ["50", "Levothyroxine"]),
    S("urti", {"opening": ["مريض 30 سنة"], "complaint": ["عنده runny nose و sore throat و mild cough"],
               "duration": ["من يومين"], "exam": ["الحرارة 37.8 والـ chest clear"],
               "investigations": ["ما طلبنا فحوصات"], "diagnosis": ["التشخيص upper respiratory tract infection"],
               "plan": ["صرفنا Paracetamol 500mg عند الحاجة و fluids"]},
      ["J06.9"], [], ["37.8", "500", "Paracetamol"]),
    S("htn", {"opening": ["مريض 60 سنة جا للمتابعة"], "complaint": ["عنده hypertension ويشتكي من headache خفيف"],
              "duration": ["من أسبوع"], "exam": ["الضغط 150/90"],
              "investigations": ["طلبنا lipid profile و serum creatinine"], "diagnosis": ["التشخيص essential hypertension"],
              "plan": ["زدنا Amlodipine إلى 10mg يومياً"]},
      ["I10"], ["lipid profile", "creatinine"], ["150/90", "10", "Amlodipine"]),
    S("mechanical_lbp", {"opening": ["مريضة 38 سنة"], "complaint": ["عندها low back pain بعد ما شالت شي ثقيل"],
                         "duration": ["من ثلاثة أيام"], "exam": ["فيه paraspinal muscle spasm والـ neurology intact"],
                         "investigations": ["طلبنا lumbar spine x-ray"], "diagnosis": ["التشخيص mechanical low back pain"],
                         "plan": ["صرفنا Ibuprofen 400mg ثلاث مرات يومياً"]},
      ["M54.5"], ["lumbar spine radiography"], ["400", "Ibuprofen"]),
    S("pneumonia", {"opening": ["مريض 67 سنة جانا الطوارئ"], "complaint": ["عنده productive cough و fever و shortness of breath"],
                    "duration": ["من خمسة أيام"], "exam": ["الحرارة 39.1 والـ respiratory rate 26 وفيه crackles في الـ right base"],
                    "investigations": ["طلبنا chest x-ray و CBC"], "diagnosis": ["التشخيص community acquired pneumonia"],
                    "plan": ["بدأنا Ceftriaxone 1g IV مرة يومياً"]},
      ["J18.9"], ["chest radiography", "complete blood count"], ["39.1", "26", "Ceftriaxone", "1"]),
    S("fever_child", {"opening": ["طفلة عمرها سنتين"], "complaint": ["عندها high fever"],
                      "duration": ["من يومين"], "exam": ["الحرارة 39.4 وما فيه focus واضح"],
                      "investigations": ["طلبنا CBC و urinalysis"], "diagnosis": ["التشخيص fever without focus"],
                      "plan": ["صرفنا Paracetamol 15mg/kg"]},
      ["R50.9"], ["complete blood count", "urinalysis"], ["39.4", "15", "Paracetamol"]),
    S("diabetes_followup", {"opening": ["مريض 55 سنة follow up سكري"], "complaint": ["عنده type 2 diabetes ويشتكي من polyuria"],
                            "duration": ["من أسبوعين"], "exam": ["الـ BMI 31 والـ foot exam normal"],
                            "investigations": ["طلبنا HbA1c و fasting blood glucose"], "diagnosis": ["التشخيص type 2 diabetes mellitus"],
                            "plan": ["زدنا Metformin إلى 1000mg مرتين يومياً"]},
      ["E11.9"], ["glycated haemoglobin", "glucose"], ["31", "1000", "Metformin"]),
]


def _text(rng: random.Random, scenario: Scenario, variant: str) -> tuple[str, list[str], list[str]]:
    p = scenario.parts
    pick = lambda key: rng.choice(p[key]) if key in p else ""  # noqa: E731
    words = [pick("opening"), pick("complaint")]
    if variant != "no_duration":
        words.append(pick("duration"))
    words.append(pick("history"))
    if variant != "no_exam":
        words.append("وفي الفحص " + pick("exam"))
    investigations = pick("investigations")
    ordered = bool(scenario.procedures) and "ما " not in investigations
    if investigations:
        words.append(investigations)
    words += [pick("diagnosis"), pick("plan")]
    documented = ["chief_complaint", "treatment_plan"] + (["physical_examination"] if variant != "no_exam" else [])
    documented += ["investigations_and_labs"] if ordered else []
    missing = ["physical_examination"] if variant == "no_exam" else []
    # "ما طلبنا شي" (nothing ordered) is said: "No investigations ordered" and "Not documented" are both faithful
    missing += [] if ordered or investigations else ["investigations_and_labs"]
    return "، ".join(w for w in words if w) + ".", documented, missing


def samples(seed: int = 7) -> list[dict]:
    """Every scenario in every variant: 54 dictations with their checks."""
    rng = random.Random(seed)
    out = []
    for scenario in SCENARIOS:
        for variant in VARIANTS:
            transcript, documented, missing = _text(rng, scenario, variant)
            facts = [f for f in scenario.facts if variant != "no_exam" or f in transcript]
            out.append({"ref": f"SYN-DICT-{scenario.key}-{variant}", "origin": "synthetic", "scenario": scenario.key,
                        "variant": variant, "transcript": transcript, "documented": documented, "missing": missing,
                        "facts": [f for f in facts if f in transcript], "icd": list(scenario.icd),
                        "procedures": list(scenario.procedures),
                        "gaps": ["examination"] if variant == "no_exam" else (["complaint_duration"] if variant == "no_duration" else [])})
    return out

