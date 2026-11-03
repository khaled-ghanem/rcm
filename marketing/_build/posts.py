"""The campaign's twelve LinkedIn posts: their text (Arabic first, English beside it), the first comment, and what each
one shows. The single source: render.py writes campaign/pXX-*/post.md and the images and PDF carousels from it,
record.py the videos (the steps of each video are in record.py, its captions here).

Rules every post follows (marketing/02_strategy.md): one audience, one idea, the promise in the first two lines, the
link in the first comment, nothing we cannot back (no customer results, no in-Kingdom hosting, no certification), the
regulatory deadline is 15 days (art. 90-13, unless the contract says otherwise), screens are synthetic data only.
"""

from __future__ import annotations

SITE = "https://teriaq-demo.tailf9229b.ts.net"  # the site today; change to the domain once it exists, then render again


def link(n: int) -> str:
    return f"{SITE}/book?utm_source=linkedin-p{n:02d}"


TAGS = "#NPHIES #دورة_الإيرادات #المطالبات_الطبية"

# a slide: kind (cover | statement | table | list | buckets | shot | diagram | cta) and its fields
POSTS: list[dict] = [
    {
        # the company page's first post (2026-11-03): the whole platform through one story, Recovery as the core
        "n": 0, "slug": "page-launch", "week": 1, "audience": "الكل", "format": "carousel",
        "where": "من صفحة ترياق (الأحد–الخميس 8–9 صباحًا بتوقيت الرياض)، ثم أعد نشره من حسابك بالنص الشخصي تحت",
        "goal": "أول منشور للصفحة: نلمس الألم (الريال المرفوض يضيع على أربع محطات، وأغلبها قبل شركة التأمين)، ونقدّم ترياق "
                "منصةً: الاسترداد أساسها، وخدمة لكل محطة. سؤال المحطات يجلب تعليقات حقيقية من أهل المجال.",
        "foot": "ترياق · منصة ذكاء اصطناعي لدورة الإيرادات الصحية",
        "tags": "#NPHIES #دورة_الإيرادات #المطالبات_الطبية #الذكاء_الاصطناعي",
        "doc_title": "الرفض لا يبدأ عند شركة التأمين",
        "ar": """الرفض لا يبدأ عند شركة التأمين.
يبدأ قبلها بأسابيع، في جملة لم تُكتب في ملف المريض.

دراسة محكّمة نُشرت هذا العام على 203 مطالبات مرفوضة في مستشفيين بالمملكة وجدت أن نحو نصف الرفض (47%) سببه التوثيق والمعلومات.

تتبّع أي ريال مرفوض، وستجده مرّ بأربع محطات:

1. في العيادة: التشخيص مكتوب، وسبب الحاجة إلى الأشعة أو التحليل غير مكتوب.
2. عند الموافقة المسبقة: الطلب خرج دون ما يثبت الحاجة.
3. قبل الرفع: رمز غير ساري، أو ورقة لم تُرفق.
4. بعد الرد: كشف الرفض وصل، والمهلة النظامية للرد بالمستندات 15 يومًا.

المحطة الرابعة هي الأصعب: مئات البنود، وفريق صغير، ووقت يمرّ. فيُشطب ما كان يمكن استرداده، ويعود السبب نفسه في الشهر التالي.

لهذا بنينا ترياق، منصة ذكاء اصطناعي لدورة الإيرادات الصحية، وبدأنا من المحطة الأصعب:

• الاسترداد: يقرأ كشف الرفض أو رسائل NPHIES، ويفرز كل بند: يُرسل اليوم، أو تنقصه ورقة واحدة يسمّيها، أو لا يستحق الاعتراض. ثم يكتب الرد بصيغة NPHIES، وكل جملة فيه مربوطة بدليلها.

وللمحطات الثلاث الأولى خدمات تعمل وحدها أو معه:
• التوثيق والترميز: من ملاحظة الطبيب إلى رموز ICD-10-AM وSBS يعتمدها المرمّز.
• فحص الموافقات المسبقة: احتمال الخصم وسببه قبل إرسال الطلب.
• فحص المطالبات: الأخطاء والأوراق الناقصة قبل الرفع.

ومعها تحليلات الرفض: أين يضيع المال، ولماذا، ومن يستطيع إصلاحه من مصدره.

ولا يُرسل شيء قبل أن يعتمده شخص من فريقكم.

سؤال لمن يعمل في المطالبات أو المرفوضات:
أي محطة من الأربع تستهلك وقت فريقك أكثر؟ اكتب رقمها في التعليقات.""",
        "en": """Denials don't start at the insurer.
They start weeks earlier, with a sentence nobody wrote in the patient's file.

A peer-reviewed study published this year, of 203 denied claims at two hospitals in Saudi Arabia, found that about half of the denials (47%) came from documentation and information issues.

Follow any denied riyal and you will find it passed four stops:

1. At the clinic: the diagnosis is written; why the patient needs the scan or the test is not.
2. At prior authorization: the request went out without what shows the need.
3. Before submission: a code not active, or a paper not attached.
4. After the answer: the rejection statement is in, and the regulatory window to answer with documents is 15 days.

The fourth stop is the hardest: hundreds of lines, a small team, and the clock running. What could have been recovered is written off, and the same cause returns next month.

That is why we built Teriaq, an AI platform for the healthcare revenue cycle, and started at the hardest stop:

• Recovery: it reads the rejection statement or the NPHIES messages and sorts every line: send today, missing one paper it names, or not worth disputing. Then it drafts the response in NPHIES terms, every statement tied to its evidence.

For the first three stops, services that work on their own or with it:
• Documentation & coding: from the doctor's note to ICD-10-AM and SBS codes the coder approves.
• Prior authorization check: the risk of a cut, and why, before the request goes.
• Claim check: errors and missing papers caught before submission.

And denial insights: where the money is lost, why, and who can fix it at the source.

Nothing is sent until a person on your team approves it.

A question for anyone in claims or denials:
Which of the four stops takes most of your team's time? Comment its number.""",
        "comment": "أشعة الرفض المجانية: شهر واحد من ردود شركات التأمين، وتقرير بحجم الرفض وأسبابه ومن أين يبدأ: {link}\n\n"
                   "مصدر الدراسة: Alumran وآخرون، Risk Management and Healthcare Policy، 2026: https://doi.org/10.2147/RMHP.S586134\n"
                   "المهلة: المادة 90-13 من اللائحة التنفيذية لنظام الضمان الصحي التعاوني، ما لم يحدد العقد غيرها.",
        "repost": """أطلقنا اليوم صفحة ترياق.

أكثر ما تعلّمناه ونحن نبنيه: الريال المرفوض لا يضيع في مكان واحد. يضيع على أربع محطات، وأغلبها قبل أن تقرأ شركة التأمين المطالبة.

بدأنا من أصعبها: كشف رفض وصل، و15 يومًا للرد.

تابعوا الصفحة، وقولوا لي في التعليقات: أي محطة تتعب فريقكم أكثر؟""",
        "spread": [
            "قبل النشر بيوم: ادعُ من يعمل في المستشفيات والمطالبات ودورة الإيرادات لمتابعة الصفحة (Invite to follow).",
            "انشره من الصفحة، ثم أعد نشره من حسابك خلال 30 دقيقة بالنص الشخصي أعلاه (لا مشاركة فارغة).",
            "اكتب أول تعليق (الرابط والمصدر) فور النشر، ولا تضع الرابط في نص المنشور.",
            "رُدّ على كل تعليق في أول ساعة، باسم الصفحة وباسمك، بجملة فيها معلومة لا «شكرًا» فقط.",
            "اطلب من 5 إلى 10 زملاء في المجال أن يعلّقوا برأيهم في المحطات، لا بإعجاب فقط.",
            "لا تعدّل المنشور في أول ساعة. وبعد يوم ثبّته في Featured في الصفحة.",
        ],
        "visual": [
            {"kind": "cover", "title": "الرفض لا يبدأ\nعند شركة التأمين.",
             "sub": "رحلة الريال المرفوض في 4 محطات، وأين يمكن إيقافه في كل واحدة."},
            {"kind": "statement", "title": "نحو نصف الرفض سببه التوثيق.",
             "body": "دراسة محكّمة على 203 مطالبات مرفوضة في مستشفيين بالمملكة: 47% من الرفض بسبب التوثيق والمعلومات، والباقي سياسات وفوترة.",
             "source": "Alumran وآخرون، Risk Management and Healthcare Policy، 2026"},
            {"kind": "station", "n": 1, "place": "في العيادة", "title": "التشخيص مكتوب.\nسبب الحاجة غير مكتوب.",
             "body": "تُطلب الأشعة أو التحليل، ولا يذكر الملف لماذا يحتاجها المريض.",
             "service": ("التوثيق والترميز", "من ملاحظة الطبيب، صوتًا أو كتابة، إلى سجل واضح ورموز يعتمدها المرمّز")},
            {"kind": "station", "n": 2, "place": "عند الموافقة المسبقة", "title": "الطلب خرج\nدون ما يثبت الحاجة.",
             "body": "وشركة التأمين تخصم الخدمة نفسها، للسبب نفسه، مرة بعد مرة.",
             "service": ("فحص الموافقات المسبقة", "احتمال الخصم على كل بند وسببه، قبل إرسال الطلب")},
            {"kind": "station", "n": 3, "place": "قبل رفع المطالبة", "title": "رمز غير ساري،\nأو ورقة لم تُرفق.",
             "body": "خطأ صغير في ملف المطالبة يكفي لرفض البند كله.",
             "service": ("فحص المطالبات", "الأخطاء والأوراق الناقصة قبل أن تصير رفضًا")},
            {"kind": "station", "n": 4, "dark": True, "place": "بعد رد شركة التأمين", "title": "كشف الرفض وصل.\n15 يومًا للرد.",
             "body": "مئات البنود وفريق صغير. فيُشطب ما كان يمكن استرداده.",
             "service": ("الاسترداد", "يفرز كل بند: يُرسل اليوم، أو تنقصه ورقة واحدة، أو لا يستحق الاعتراض. ويكتب الرد بصيغة NPHIES بأدلته"),
             "core": "نبدأ من هنا",
             "source": "المهلة: المادة 90-13 من اللائحة التنفيذية لنظام الضمان الصحي التعاوني، ما لم يحدد العقد غيرها"},
            {"kind": "station", "place": "وبعد الرحلة", "title": "حتى لا يتكرر\nالشهر القادم.",
             "body": "الرفض نفسه يعود كل شهر، لأن أحدًا لا يرى من أين يبدأ.",
             "service": ("تحليلات الرفض", "أين يضيع المال، ولماذا، ومن يستطيع إصلاحه من مصدره")},
            {"kind": "cta", "title": "ترياق\nمنصة ذكاء اصطناعي\nلدورة الإيرادات الصحية",
             "sub": "نبدأ من المحطة الأصعب، ولا يُرسل شيء قبل أن يعتمده فريقك."},
        ],
    },
    {
        "n": 1, "slug": "launch", "week": 1, "audience": "الكل", "format": "image",
        "goal": "الإطلاق: نعرّف المشكلة (المهلة) والوعد في صورة واحدة، ونجمع أول المهتمين بكلمة «أشعة».",
        "ar": """كشف الرفض وصل، والمهلة النظامية للرد بالمستندات 15 يومًا.

وفي هذه الأيام القليلة على الفريق أن يعرف لكل بند:
هل يُرسل الآن؟ أم تنقصه ورقة؟ أم أن الرفض صحيح ولا يستحق الاعتراض؟

لهذا بنيتُ ترياق، منصة ذكاء اصطناعي لدورة الإيرادات الصحية. ونبدأ بوكيل الاسترداد:
• يقرأ رسائل NPHIES أو ملف الرفض كما يصدّره نظامكم
• يفرز كل بند: جاهز الآن، أو تنقصه ورقة واحدة يسمّيها، أو غير قابل للاسترداد
• يكتب الرد بصيغة NPHIES وكل جملة فيه مربوطة بدليلها، ولا يُرسل شيء قبل اعتماد فريقكم

وأول خطوة مع أي منشأة «أشعة الرفض»: شهر واحد من ردود شركات التأمين، وتقرير خلال 48 ساعة، مجانًا.

إن كنت تعمل في المرفوضات أو المطالبات أو دورة الإيرادات، اكتب «أشعة» في التعليقات وأتواصل معك.""",
        "en": """The rejection statement is in, and the regulatory window to answer with documents is 15 days.

In those few days the team has to know, line by line:
Can it go back now? Is it missing a paper? Or is the denial right and not worth disputing?

That is why I built Teriaq, an AI platform for the healthcare revenue cycle. We start with the recovery agent:
• It reads NPHIES messages, or the rejection file your system exports
• It sorts every line: ready now, missing one paper it names, or not recoverable
• It drafts the response in NPHIES terms, every statement tied to its evidence, and nothing is sent until your team approves

The first step with any provider is the Denial X-ray: one month of payer responses, a report within 48 hours, free.

If you work in denials, claims or revenue cycle, comment "X-ray" and I will reach out.""",
        "comment": "أشعة الرفض المجانية: {link}",
        "visual": [
            {"kind": "buckets", "dark": True, "title": "كشف الرفض وصل.\n15 يومًا للرد.",
             "items": [("ready", "جاهز يُرسل الآن"), ("document", "تنقصه ورقة واحدة"), ("close", "غير قابل للاسترداد")],
             "source": "المهلة: المادة 90-13 من اللائحة التنفيذية لنظام الضمان الصحي التعاوني، ما لم يحدد العقد غيرها"},
        ],
    },
    {
        "n": 2, "slug": "mn-1-1", "week": 1, "audience": "المستشفيات والمجمعات", "format": "carousel",
        "goal": "نثبت الخبرة في أكبر سبب رفض (الضرورة الطبية)، ونقدّم فكرة «الورقة الواحدة» كحل عملي يقدر القسم يطبقه.",
        "ar": """MN-1-1 ليس نهاية المطالبة.

«الخدمة غير مبررة طبيًا» من أكثر أسباب الرفض تكرارًا، وأغلب الأقسام تتعامل معه بطريقة واحدة: تطلب من الطبيب الملف كله.
فيتأخر الرد، ويضيع وقت الطبيب، وتمر المهلة.

في الصفحات: الورقة الواحدة التي تكفي لكل نوع خدمة وزيارة، وماذا يجب أن تقول، وماذا تفعل إن لم تكفِ.

احفظ الملف لفريقك، وقل لي في التعليقات: ما أكثر خدمة تُرفض عندكم بسبب الضرورة الطبية؟""",
        "en": """MN-1-1 is not the end of the claim.

"Not medically justified" is one of the most common denials, and most teams answer it the same way: they ask the doctor for the whole file.
The response is late, the doctor's time is gone, and the deadline passes.

Inside: the one paper that answers it for each kind of service and visit, what it must say, and what to do when it is not enough.

Save it for your team, and tell me in the comments: which service is denied most often for medical necessity where you work?""",
        "comment": "إن أردت أن تعرف كم من رفضكم MN-1-1 وما الورقة لكل بند، أشعة الرفض مجانًا: {link}",
        "visual": [
            {"kind": "cover", "kicker": "للمرفوضات في المستشفيات والمجمعات", "title": "MN-1-1\nليس نهاية المطالبة",
             "sub": "الورقة الواحدة التي تعيد بند «غير مبرر طبيًا»"},
            {"kind": "statement", "kicker": "ماذا يعني MN-1-1؟",
             "title": "«الخدمة غير مبررة طبياً بناءً على إرشادات \"الممارسة الكلينيكية\"، دون تشخيص إضافي داعم»",
             "body": "نص الرمز كما في قائمة رموز NPHIES. وفي دراسة على قرابة 14 ألف مطالبة افتقر 40% منها إلى مبرر طبي مناسب (Glance)."},
            {"kind": "statement", "kicker": "الخطأ الشائع", "title": "طلب الملف كله من الطبيب",
             "body": "يتأخر الرد، ويضيع وقت الطبيب في البحث، وتمر مهلة الـ15 يومًا. والملف كله لا يقوّي الرد: الجملة الصحيحة في الورقة الصحيحة هي ما يكفي."},
            {"kind": "table", "kicker": "الورقة تتبع الخدمة ونوع الزيارة", "head": ("الحالة", "الورقة التي تكفي"),
             "rows": [("فحص أو أشعة طُلبت في العيادة", "ملاحظة الطبيب في تلك الزيارة"),
                      ("عملية أو إجراء", "تقرير العملية"),
                      ("خدمة في الطوارئ", "ملاحظة طبيب الطوارئ مع العلامات الحيوية"),
                      ("تنويم", "ملخص الخروج"),
                      ("دواء", "نتيجة تحليل أو ملاحظة تبيّن السبب")]},
            {"kind": "list", "kicker": "ماذا يجب أن تقول الورقة؟", "title": "سبب سريري يسمّي هذه الخدمة بعينها",
             "items": ["الشكوى أو النتيجة أو العلاج الذي لم ينجح", "ومع الأشعة والطوارئ: الفحص السريري أو العلامات الحيوية",
                       "جملة تذكر الخدمة نفسها، لا خدمة أخرى في نفس الزيارة"]},
            {"kind": "statement", "kicker": "وإن لم تكفِ الورقة؟", "title": "لا تخمّن. اسأل الطبيب سؤالًا محددًا.",
             "body": "سؤال توثيق يذكر ما ينقص بالضبط، ليضيف الطبيب ملحقًا مؤرخًا بتوقيعه. لا جملة في الرد بلا دليل في الملف."},
            {"kind": "cta", "title": "كم من رفضك MN-1-1؟\nومن أين يبدأ؟",
             "sub": "أرسل شهرًا من ردود شركات التأمين، ونعيد لك الجواب خلال 48 ساعة."},
        ],
    },
    {
        "n": 3, "slug": "poll", "week": 1, "audience": "الكل", "format": "poll",
        "goal": "وصول أوسع (الاستطلاعات تأخذ أعلى ظهور)، ونعرف أي ألم نبدأ به في المحتوى التالي.",
        "ar": """سؤال لمن يعمل في المطالبات والمرفوضات:

ما أكثر سبب رفض يأخذ من وقت فريقك هذا الشهر؟

سأشارك النتائج الأسبوع القادم، ومعها ما تقوله الدراسات المنشورة عن السوق.""",
        "en": """A question for everyone working claims and denials:

Which denial reason takes most of your team's time this month?

I will share the results next week, with what the published studies say about the market.""",
        "poll": ["مبرر طبي غير كافٍ", "موافقة مسبقة", "ترميز أو تسعير", "أهلية أو تغطية"],
        "poll_en": ["Medical necessity", "Prior authorization", "Coding or pricing", "Eligibility or coverage"],
        "comment": "",
        "visual": [],
    },
    {
        "n": 4, "slug": "worklist-video", "week": 2, "audience": "المستشفيات والمجمعات", "format": "video",
        "goal": "نُري المنتج الحقيقي: من كشف رفض محمّل إلى قائمة عمل مفروزة ورد جاهز، في أقل من دقيقة.",
        "ar": """من كشف الرفض إلى قائمة عمل، في أقل من دقيقة.

ما ترونه شاشة ترياق الحقيقية، ببيانات تجريبية:
• كل بند مرفوض في مكانه: جاهز الآن، أو تنقصه ورقة واحدة، أو غير قابل للاسترداد
• مرتّب بالمهلة والمبلغ، ومعه سبب الرفض
• والجاهز يفتح على رده: تصحيح وإعادة إرسال، أو رسالة إعادة تقييم بصيغة NPHIES

لا يُرسل شيء قبل أن يعتمده فريقكم.

لو أردت أن ترى كشفكم أنتم هكذا، الرابط في أول تعليق.""",
        "en": """From the rejection statement to a worklist, in under a minute.

What you see is Teriaq's real screen, with synthetic data:
• Every denied line in its place: ready now, missing one paper, or not recoverable
• Ordered by deadline and amount, with the denial reason
• And a ready line opens on its response: correct and resubmit, or a re-adjudication message in NPHIES terms

Nothing is sent until your team approves it.

If you want to see your own statement like this, the link is in the first comment.""",
        "comment": "أشعة الرفض على كشفكم أنتم، مجانًا: {link}",
        "captions": ["كشف الرفض محمّل: كل بند في مكانه", "الجاهز يُرسل اليوم، مرتّبًا بالمهلة",
                     "الرد جاهز بصيغة NPHIES، وفريقك يعتمد قبل أي إرسال"],
        "intro": "من كشف الرفض إلى قائمة عمل\nفي أقل من دقيقة",
        "visual": [],
    },
    {
        "n": 5, "slug": "rcm-companies", "week": 2, "audience": "شركات تشغيل دورة الإيرادات", "format": "carousel",
        "goal": "نكلّم شركات التشغيل بلغة ربحها: بنود مغلقة أكثر لكل موظف، ومساحة لكل عميل، وتقرير تقدّمه له.",
        "ar": """إن كنت تشغّل دورة الإيرادات لعدة منشآت، فربحك في رقم واحد: كم بندًا يغلقه كل موظف في اليوم.

وأغلب الوقت يضيع قبل العمل نفسه: فتح كل بند لمعرفة ما يحتاجه، ثم طلب أوراق لا تلزم.

في الصفحات: كيف يصل كل بند مفروزًا قبل أن يُفتح، ومساحة منفصلة لكل عميل، وتقرير تقدّمه له.

نجرّبه معك على شهر من ردود أحد عملائك، مجانًا.""",
        "en": """If you run revenue cycle for several providers, your margin is one number: how many lines each specialist closes a day.

Most of the time goes before the work itself: opening each line to see what it needs, then asking for papers that are not needed.

Inside: how every line arrives sorted before it is opened, a separate workspace per client, and a report to hand each one.

We will try it with you on one month of one client's payer responses, free.""",
        "comment": "تجربة على شهر من ردود أحد عملائك: {link}",
        "visual": [
            {"kind": "cover", "kicker": "لشركات تشغيل دورة الإيرادات", "title": "نفس الفريق،\nبنود مغلقة أكثر لكل عميل",
             "sub": "الفرز قبل الفتح، ومساحة لكل عميل، وتقرير تقدّمه له"},
            {"kind": "statement", "kicker": "أين يضيع الوقت؟", "title": "في فتح البند لمعرفة ما يحتاجه",
             "body": "ثم في طلب أوراق لا تلزم، وانتظارها، ثم اكتشاف أن الرفض كان صحيحًا من الأساس."},
            {"kind": "buckets", "kicker": "الفرز قبل الفتح", "title": "كل بند يصل مصنّفًا",
             "items": [("ready", "جاهز الآن: الرد مكتوب"), ("document", "ورقة واحدة: يسمّيها"), ("close", "غير قابل للاسترداد: ومصدره")],
             "note": "مرتّبًا بالمهلة والمبلغ"},
            {"kind": "statement", "kicker": "لكل عميل مساحته", "title": "منشآتك منفصلة تمامًا",
             "body": "لكل عميل فروعه وأشخاصه وصلاحياته وتقاريره. ولا يرى أحد بيانات غيره."},
            {"kind": "list", "kicker": "تقرير تقدّمه لعميلك", "title": "أشعة الرفض لكل منشأة",
             "items": ["كم ضاع هذا الشهر، ولماذا", "من أين بدأ كل رفض: التسجيل، الموافقات، الترميز، التوثيق",
                       "رموز الرفض الأكثر تكرارًا، والطريق المعتاد لكل رمز"]},
            {"kind": "cta", "title": "جرّبه على شهر\nمن ردود أحد عملائك",
             "sub": "مجانًا، وبحساب منفصل لعميلك."},
        ],
    },
    {
        "n": 6, "slug": "clinics", "week": 2, "audience": "العيادات والمجمعات الصغيرة", "format": "image",
        "goal": "رسالة بسيطة للعيادة الصغيرة: لا تحتاج خبيرًا متفرغًا لتسترد المرفوض.",
        "ar": """في كثير من العيادات لا يوجد قسم مرفوضات.
يصل كشف الرفض، ولا أحد يعرف ماذا يرد، فيُشطب المبلغ.

ترياق مصمم لهذه الحالة بالذات:
ترفع كشف الرفض كما يصدّره نظامك، فتعرف لكل بند ماذا ترسل، وما الورقة الوحيدة الناقصة إن وُجدت، وما لا يستحق الاعتراض.

نبدأ بأشعة الرفض مجانًا، لتعرف الرقم قبل أن تقرر.""",
        "en": """Many clinics have no denials team.
The statement arrives, nobody knows how to answer it, and the amount is written off.

Teriaq is built for exactly this:
You upload the statement as your system exports it, and for each line you know what to send, the one missing paper if any, and what is not worth disputing.

We start with a free Denial X-ray, so you know the number before you decide.""",
        "comment": "أشعة الرفض لعيادتك: {link}",
        "visual": [
            {"kind": "steps", "dark": True, "title": "لا تحتاج قسم مرفوضات\nلتسترد ما رُفض",
             "items": ["ارفع كشف الرفض كما يصدّره نظامك", "اعرف ماذا ترسل اليوم", "واعرف الورقة الوحيدة الناقصة"]},
        ],
    },
    {
        "n": 7, "slug": "one-paper-video", "week": 3, "audience": "الكل", "format": "video",
        "goal": "ندلّل على الميزة الأساسية: البند يطلب ورقة واحدة، وترياق يقرأها ويكتب المبرر أو سؤال الطبيب.",
        "ar": """ورقة واحدة، لا ملف المريض كله.

في الفيديو بند رُفض لأنه «غير مبرر طبيًا»:
• ترياق يسمّي الورقة الوحيدة التي تكفيه: تقرير العملية
• تُرفع الورقة، فيقرأها ويقتبس منها حرفيًا السبب السريري
• إن كفت: المبرر ورسالة إعادة التقييم بصيغة NPHIES جاهزان
• وإن لم تكفِ: سؤال محدد للطبيب بما ينقص، بدل التخمين

الشاشة حقيقية، والبيانات تجريبية.""",
        "en": """One paper, not the patient's whole file.

In the video, a line denied as "not medically justified":
• Teriaq names the one paper that answers it: the operative report
• The paper is uploaded; it reads it and quotes the clinical reason word for word
• If it is enough: the justification and the re-adjudication message in NPHIES terms are ready
• If not: a precise question to the doctor about what is missing, instead of a guess

The screen is real; the data is synthetic.""",
        "comment": "جرّبه على رفضكم أنتم: {link}",
        "captions": ["البند يطلب ورقة واحدة فقط", "ترياق يقرأ الورقة ويقتبس منها حرفيًا",
                     "المبرر ورسالة إعادة التقييم جاهزان"],
        "intro": "ورقة واحدة،\nلا ملف المريض كله",
        "visual": [],
    },
    {
        "n": 8, "slug": "right-denial", "week": 3, "audience": "المستشفيات والمجمعات", "format": "carousel",
        "goal": "نبني الثقة: الأداة تقول «لا تعترض» حين يكون الرفض صحيحًا، وتسمّي مصدره ليُصلح.",
        "ar": """أحيانًا يكون أفضل رد على الرفض: لا تعترض.

الاعتراض على رفض صحيح يكلّف مرتين: وقت الفريق، وثقة شركة التأمين في اعتراضاتك القادمة.

لكن الإغلاق ليس النهاية. السؤال المهم: من أين بدأ هذا الرفض؟ من التسجيل؟ الموافقات؟ الترميز؟
لأن ما لا يُصلح عند مصدره يعود الشهر القادم.

في الصفحات: متى لا تعترض، وكيف تحوّل الرفض الصحيح إلى إصلاح لا يتكرر.""",
        "en": """Sometimes the best answer to a denial is: do not dispute it.

Disputing a correct denial costs twice: your team's time, and the payer's trust in your next appeals.

But closing it is not the end. The question that matters: where did this denial start? Registration? Approvals? Coding?
What is not fixed at its source comes back next month.

Inside: when not to dispute, and how to turn a correct denial into a fix that does not repeat.""",
        "comment": "أشعة الرفض تبيّن مصدر كل رفض في كشفكم: {link}",
        "visual": [
            {"kind": "cover", "kicker": "للمرفوضات في المستشفيات والمجمعات", "title": "ليس كل رفض\nيستحق الاعتراض",
             "sub": "متى تغلق، ولماذا يوفر ذلك مالك"},
            {"kind": "statement", "kicker": "التكلفة الخفية", "title": "الاعتراض على رفض صحيح يكلّف مرتين",
             "body": "وقت الفريق الذي كان لبند قابل للاسترداد، وثقة شركة التأمين في اعتراضاتك القادمة."},
            {"kind": "list", "kicker": "أمثلة على رفض صحيح", "title": "يُغلق ولا يُعترض عليه",
             "items": ["مطالبة مكررة أُرسلت من قبل", "مطالبة رُفعت بعد مهلة الرفع",
                       "خدمة غير مشمولة بالتغطية", "موافقة مسبقة منتهية"]},
            {"kind": "statement", "kicker": "لكن الإغلاق ليس النهاية", "title": "من أين بدأ هذا الرفض؟",
             "body": "التسجيل، أو الموافقات، أو الترميز، أو التوثيق، أو الفوترة. ما لا يُصلح عند مصدره يعود الشهر القادم."},
            {"kind": "shot", "kicker": "ترياق يغلق البند ويسمّي مصدره", "image": "closed-owners-ar.png",
             "caption": "من أين بدأت المرفوضات المغلقة: شاشة من ترياق، ببيانات تجريبية"},
            {"kind": "cta", "title": "اعرف من أين يبدأ\nالرفض عندكم",
             "sub": "أشعة الرفض: شهر واحد من الردود، وتقرير خلال 48 ساعة، مجانًا."},
        ],
    },
    {
        "n": 9, "slug": "workspaces", "week": 3, "audience": "شركات تشغيل دورة الإيرادات", "format": "image",
        "goal": "نوضح لشركات التشغيل أن كل عميل منفصل، وأن التقرير أداة تقدمها لعملائها.",
        "ar": """سؤال يصلني من شركات تشغيل دورة الإيرادات: «هل تُخلط بيانات عملائنا؟»

لا. لكل منشأة تعمل لها مساحة منفصلة:
• كشوف الرفض وقائمة العمل الخاصة بها
• فروعها وأشخاصها وصلاحياتهم
• وتقرير «أشعة الرفض» الخاص بها، تقدّمه أنت لها""",
        "en": """A question I get from revenue-cycle companies: "Will our clients' data be mixed?"

No. Each provider you work for has its own workspace:
• Its rejection statements and its worklist
• Its branches, people and their permissions
• And its own Denial X-ray report, which you hand to it""",
        "comment": "تجربة على شهر من ردود أحد عملائك: {link}",
        "visual": [
            {"kind": "diagram", "title": "لكل عميل مساحة منفصلة،\nوتقرير تقدّمه له",
             "center": "شركتك", "clients": ["عميل 1", "عميل 2", "عميل 3"],
             "lane": ["كشف الرفض", "قائمة العمل", "التقرير"]},
        ],
    },
    {
        "n": 10, "slug": "denial-xray", "week": 4, "audience": "الكل", "format": "carousel",
        "goal": "نشرح العرض المجاني بوضوح: ماذا نحتاج، وماذا يصلك، ولماذا يستحق.",
        "ar": """«أشعة الرفض»: ماذا تعرف عن مرفوضاتك خلال 48 ساعة؟

نحتاج شيئًا واحدًا: شهرًا من ردود شركات التأمين، في ملف Excel أو CSV كما يصدّره نظامك. ونرتّب نحن أعمدته.

ويصلك تقرير:
• كم ضاع، ونسبته، وكيف تغيّر من شهر لشهر
• لماذا: أسباب الرفض الأكثر تكرارًا ومن يصلح كلًّا منها
• أين: شركات التأمين والأقسام والخدمات
• ورموز الرفض عند كل شركة تأمين، والطريق المعتاد للرد على كل رمز

مجانًا، والتقرير يبقى لك.""",
        "en": """The Denial X-ray: what do you learn about your denials in 48 hours?

We need one thing: one month of payer responses, in an Excel or CSV file as your system exports it. We arrange its columns.

You receive a report:
• How much was lost, its rate, and how it moved month to month
• Why: the most frequent denial reasons and who fixes each
• Where: payers, departments and services
• And each payer's denial codes, with the usual way back for each

Free, and the report is yours.""",
        "comment": "احجز أشعة الرفض: {link}",
        "visual": [
            {"kind": "cover", "kicker": "العرض المجاني", "title": "أشعة الرفض",
             "sub": "ماذا تعرف عن مرفوضاتك خلال 48 ساعة"},
            {"kind": "statement", "kicker": "ما نحتاجه منك", "title": "شهر واحد من ردود شركات التأمين",
             "body": "ملف Excel أو CSV كما يصدّره نظامك، بلا أسماء المرضى ولا أرقامهم. ونرتّب نحن أعمدته."},
            {"kind": "shot", "kicker": "كم ضاع، ولماذا", "image": "xray-top-ar.png",
             "caption": "صفحة من تقرير الأشعة، ببيانات تجريبية"},
            {"kind": "shot", "kicker": "ومن أين يبدأ", "image": "xray-reasons-ar.png",
             "caption": "أسباب الرفض ومن يصلح كلًّا منها، ببيانات تجريبية"},
            {"kind": "list", "kicker": "ويصلك أيضًا", "title": "الطريق المعتاد لكل رمز رفض",
             "items": ["تصحيح المطالبة وإعادة تقديمها", "إعادة تقديم مع المبرر الطبي أو المستند الناقص",
                       "اعتراض بما يغطيه العقد", "أو: نادرًا ما يُسترد، وكيف يُمنع من مصدره"]},
            {"kind": "cta", "title": "مجانًا،\nوالتقرير يبقى لك", "sub": "جلسة 30 دقيقة، ثم التقرير خلال 48 ساعة."},
        ],
    },
    {
        "n": 11, "slug": "clinic-video", "week": 4, "audience": "العيادات والمجمعات الصغيرة", "format": "video",
        "goal": "نُري العيادة الصغيرة أن العمل اليومي قصير وواضح: قائمة اليوم وملف Excel لموظف التأمين.",
        "ar": """عيادة بموظف تأمين واحد: كم يحتاج المرفوض من وقته؟

مع ترياق، دقائق كل يوم:
• قائمة اليوم: الجاهز للإرسال، مرتّبًا بالمهلة
• في ملف Excel لموظف التأمين إن أراد
• وما ينقصه ورقة واحدة يُطلب من صاحبه، والورقة مسمّاة بالضبط

الشاشة حقيقية، والبيانات تجريبية.""",
        "en": """A clinic with one insurance officer: how much of their day do denials take?

With Teriaq, minutes a day:
• Today's list: what is ready to send, ordered by deadline
• In an Excel file for the insurance officer, if they prefer
• And what is missing one paper is asked of the right person, with the paper named exactly

The screen is real; the data is synthetic.""",
        "comment": "أشعة الرفض لعيادتك، مجانًا: {link}",
        "captions": ["قائمة اليوم: الجاهز للإرسال، مرتّبًا بالمهلة", "وفي ملف Excel لموظف التأمين",
                     "وما ينقصه ورقة واحدة: مسمّاة بالضبط"],
        "intro": "عيادة بموظف تأمين واحد:\nدقائق كل يوم",
        "visual": [],
    },
    {
        "n": 12, "slug": "offer", "week": 4, "audience": "الكل", "format": "image",
        "goal": "العرض صريحًا: الأشعة مجانًا ثم سعر الإطلاق لأول 3 أشهر، مع دعوة واحدة.",
        "ar": """إن كان كشف الرفض عندكم يُراجع بندًا بندًا، فهذا عرضنا لهذا الشهر:

١. أشعة الرفض مجانًا: شهر واحد من ردود شركات التأمين، وتقرير خلال 48 ساعة
٢. ثم اشتراك في استرداد المرفوضات بسعر الإطلاق لأول ثلاثة أشهر، حسب حجم مطالباتكم

للمستشفيات والمجمعات الطبية، ولشركات تشغيل دورة الإيرادات، وللعيادات.

الرابط في أول تعليق، أو اكتب «أشعة» وأتواصل معك.""",
        "en": """If your rejection statements are worked line by line, this is our offer this month:

1. A free Denial X-ray: one month of payer responses, a report within 48 hours
2. Then a Denial Recovery subscription at the launch price for the first three months, set by your claim volume

For hospitals and medical complexes, revenue-cycle companies and clinics.

The link is in the first comment, or comment "X-ray" and I will reach out.""",
        "comment": "احجز أشعة الرفض: {link}",
        "visual": [
            {"kind": "offer", "dark": True, "title": "ابدأ بأشعة الرفض",
             "items": [("مجانًا", "شهر من ردود شركات التأمين، وتقرير خلال 48 ساعة"),
                       ("سعر الإطلاق", "لأول 3 أشهر من الاشتراك، حسب حجم مطالباتكم")]},
        ],
    },
]
