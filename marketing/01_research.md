# البحث قبل الحملة (2026-11-03)

الهدف: نعرف المشكلة اللي بنحلها، ومين عنده المشكلة دي، ومين بيحلها غيرنا وبيقول إيه، قبل ما نكتب رسالة أو بوست.
درجة الثقة مكتوبة جنب كل رقم. أغلب الأرقام المنشورة عن السوق السعودي جاية من شركات بتبيع حلول، فهي "تقديرات سوق" مش إحصاءات رسمية.

## 1. المشكلة: حجمها وسببها

| المعلومة | الرقم | المصدر | الثقة |
|---|---|---|---|
| نسبة الرفض الأولي في المستشفيات الصغيرة والمتوسطة | 15–25% | Glance (ورقة 2025) | تقدير شركة |
| نسبة الرفض في الفوترة اليدوية | 18–26% | Tadbir (صفحة بيع) | تقدير شركة |
| مطالبات بلا مبرر طبي كافٍ | 40.5% من 13,974 مطالبة | Glance | دراسة شركة |
| مطالبات فيها أخطاء ترميز | 27.8% | Glance | دراسة شركة |
| أسباب الرفض في دراسة محكّمة (203 مطالبات مرفوضة، مستشفيان حكوميان في الشرقية، 2023–2024) | 47.3% توثيق ومعلومات، 52.7% سياسات وإقرار وفوترة | Alumran وآخرون، RMHP 2026 (doi 10.2147/RMHP.S586134) | محكّم؛ لا تعطي نسبة رفض عامة (رقم «~15%» القديم هنا لم يُوجد في المصدر، شُطب 2026-11-03) |
| البنود المخفّضة في بيانات SGH عندنا | 25.5% | تقريرنا `docs/reports/holdout_report.md` | بياناتنا |
| الضرورة الطبية من الرفض المرمّز عندنا | 49% | نفس التقرير | بياناتنا |
| خسارة المنشآت من أخطاء المطالبات | 5–12% من الإيراد | تقرير شركة تأمين نقلته Cirrus | تقدير |
| مطالبات مرفوضة لا يُعاد رفعها أبدًا | حتى 65% | HFMA / Change Healthcare (أمريكا) | مرجع دولي |
| حجم المطالبات في المملكة | 50–65 مليون مطالبة سنويًا، NPHIES يحمل ~90% | Santechture | تقدير شركة |

**الخلاصة:** المشكلة حقيقية وكبيرة، والسبب الأكبر هو **المبرر الطبي والتوثيق**، يليه الترميز والموافقات المسبقة.
والفلوس بتضيع في مكانين:
- **رفض بيتشطب** لأن الفريق ما لحقش المهلة أو ما عرفش يرد إزاي.
- **رفض بيتكرر** كل شهر لنفس السبب.

**المهلة النظامية للرد على الرفض بالمستندات المؤيدة 15 يومًا** (اللائحة التنفيذية، المادة 90-13)، ما لم يحدد العقد غير ذلك. أما الـ30 يومًا فهي مهلة رفع المطالبة من تاريخ الخدمة (المادتان 90-7 و97). (مُراجع على نص اللائحة المحفوظ في المشروع، `rcm/world/official.py`.)

## 2. مين بيشتغل على المشكلة جوه المنشأة

- **قسم المرفوضات / المطالبات:** بيراجع كشف الرفض بند بند وخدمة بخدمة. ده المستخدم اليومي.
- **قسم الموافقات:** بيتعامل مع الموافقات المسبقة.
- **الترميز والتوثيق الطبي (CDI):** بيتعامل مع أخطاء الكود والمبرر.
- **مدير دورة الإيرادات + المدير المالي:** صاحب القرار والميزانية، وبيتقاس على نسبة التحصيل.
- **نقص الكوادر:** دراسة 2025 عن مستشفى سعودي ذكرت نقص المرمّزين المدرّبين كأكبر عائق. ومتوسط راتب المرمّز حوالي 60–80 ألف ريال سنويًا (أدلة رواتب، ثقة ضعيفة). والسعودة بتوسّع نطاقها في القطاع الصحي من أكتوبر 2025.

## 3. المنافسون في السعودية وبيقولوا إيه

| المنافس | النوع | رسالته | ملاحظتنا |
|---|---|---|---|
| **Primo – Revenue Guard** | متخصص في المرفوضات | يراجع كل كشف رفض، يرتّب بالمهلة، "الناقص يُطلب ولا يُخترع"، طبيب مسمّى يؤكد الدليل الجديد، استضافة داخل المملكة، **مراجعة مجانية لشهر من المرفوضات** | **أقرب منافس لنا وبنفس العرض المجاني.** لازم نتميز عليه بوضوح |
| **Athir RCM** | نظام RCM كامل سعودي | 200+ منشأة، "30% أقل رفض و45% تحصيل أعلى" | منصة كاملة، تبيع للكل |
| **Waseel** | نظام RCM + ربط NPHIES | باقة 1,499 ريال لـ500 معاملة | رخيص وواسع، للعيادات |
| **Cirrus / iCenna / MegaClaim / SBS** | أنظمة مستشفيات بوحدة RCM | "متوافق مع NPHIES" | الرفض جزء صغير من نظام كبير |
| **Selat** | شركة تشغيل RCM مرخّصة | "أول مزوّد RCM مرخّص"، عملاء حكوميون | شريك محتمل أكثر منه منافس |
| **Accumed (Gulf Capital)** | تشغيل فوترة خليجي | يخدم الإمارات والسعودية والكويت | شريك محتمل |
| **Glance** | فاحص مطالبات قبل الإرسال | تقارير ودراسات عن أسباب الرفض | منافس في "المنع" مش "الاسترداد" |

**عالميًا (للمقارنة):**
- **Waystar:** يتكلم بالنتيجة المرقّمة ("منعنا 15 مليار دولار رفض، ووقت الاعتراض أقل 90%").
- **Adonis:** "طبقة تنسيق" بوكلاء مع إنسان يعتمد.
- **AKASA:** ذكاء اصطناعي للمطالبات.

الدرس من الاتنين:
- **الكبار بيبيعوا بالنتيجة المرقّمة، مش بكلمة "ذكاء اصطناعي".**
- **الصغار بيكسبوا بالتخصص في مرحلة واحدة.**

## 4. ما يميزنا فعلًا (مبني ومُختبر، مش وعود)

- **مستند واحد بس لكل بند:** بنقول للفريق الورقة الوحيدة المطلوبة للبند ده (ملاحظة العيادة لتاريخ الزيارة، تقرير العملية، ...) بدل طلب الملف الطبي كله. ومحدّش من المنافسين قايلها بالوضوح ده.
- **الرد جاهز بلغة NPHIES:** رسالة Communication لإعادة التقييم (re-adjudication)، أو إلغاء وإعادة إرسال (WI)، أو سؤال توثيق للطبيب. مش مجرد خطاب.
- **كل جملة بدليل:** فاحص يحذف أي جملة مالهاش دليل، والقرار دايمًا لإنسان.
- **تصنيف فوري:** جاهز الآن / يحتاج ورقة واحدة / غير قابل للاسترداد. اختبرناه على 29 حالة مصممة و22 ورقة نموذجية بدون خطأ.
- **العربي والإنجليزي** في الشاشات والخطابات.

**نقطة ضعف لازم نكون صادقين فيها:** ما عندناش لسه نتيجة استرداد حقيقية من عميل. أول تجربة هي اللي هتديلنا الرقم.

## 5. LinkedIn: إيه اللي بيشتغل

- **أعلى تفاعل:** ملفات PDF متعددة الصفحات (كاروسيل)، بعدها الفيديو القصير، بعدها النص.
  - الأرقام بتختلف حسب المصدر (من 1.6% لحد 6.6%)، لكن **الترتيب ثابت** في كل المصادر.
- **متوسط تفاعل القطاع الصحي** على LinkedIn: حوالي 3.3%.
- **حساب المؤسس الشخصي** بيوصل أبعد بكتير من صفحة الشركة، فالحملة لازم تتنشر من حسابك والصفحة تشاركها.

## المصادر

- Glance: [أسباب الرفض](https://www.glance.care/knowledge-center/9-reasons-health-claims-rejected-saudi-arabia)، [ورقة 3 مليار ريال](https://www.glance.care/whitepapers/saudi-healthcare-providers-denied-billions-sar-insurance)
- [MedCodex: أسباب رفض NPHIES](https://medcodexhealth.com/blog/nphies-claim-rejections-saudi-arabia-how-to-reduce)
- [Dovepress 2025: التوثيق السريري ومعالجة المطالبات](https://www.dovepress.com/optimizing-health-insurance-claims-processing-the-role-of-clinical-doc-peer-reviewed-fulltext-article-RMHP)
- [Waseel: دليل RCM في السعودية](https://waseel.com/resources/revenue-cycle-management-software-in-saudi-arabia-a-complete-guide-for-healthcare-providers/)، [أسعار Waseel](https://waseel.com/wrcm/)
- [Athir RCM](https://athir.com.sa/en/athir-rcm-review/)، [Cirrus KSA](https://www.getcirrus.com/ksa/rcm)، [Primo Revenue Guard](https://primo-rpa.com/solutions/revenue-guard)، [MedyNeed](https://medyneed.com/)، [MegaClaim](https://megamind-it.com/megaclaim-rcm-revenue-cycle-management/)، [SBS](https://sbs-me.com/healthcare/rcm/)
- [Selat في Global Health 2025](https://connections.globalhealthsaudi.com/event/global-health-exhibition-2025/product/UHJvZHVjdF8xMzQ5MzMw)، [MEED: Gulf Capital وAccumed](https://www.meed.com/gulf-capital-invests-healthcare-billing-provider/)
- [Santechture: تطور RCM في المملكة](https://www.santechture.com/news/evolution-of-rcm-in-ksa-white-paper)، [سوق التشغيل الخارجي للمستشفيات](https://www.globenewswire.com/news-release/2025/05/13/3079853/28124/en/Saudi-Arabia-5-3-Bn-Hospital-Outsourcing-Market-Trends-Competition-Forecasts-and-Opportunities-2020-2024-2025-2030F.html)
- [دليل الاستثمار الصحي (Vision 2030)](https://vision2030.ai/investment/guides/healthcare-investment/)، [ملخص القطاع الخاص (Argaam)](https://argaamplus.s3.amazonaws.com/efab2513-3051-47f5-a1ec-40c6b276c6a1.pdf)
- [SAMA: شركات التأمين كـTPA](https://rulebook.sama.gov.sa/en/3-insurance-companies-acting-third-party-administrator-tpa%E2%80%99s)، [Total Care Saudi](https://tcs-ksa.com/)
- [عوائق الترميز الطبي في مستشفيات المملكة (2025)](https://fjssj.journals.ekb.eg/article_394763.html?lang=en)، [السعودة في القطاع الصحي 2025](https://neelim.com/blog/saudization-2025-healthcare-mandates)
- [Waystar: مكالمة نتائج الربع الرابع 2025](https://www.marketbeat.com/earnings/reports/2026-2-17-waystar-holding-corp-stock/)، [Adonis جولة 40 مليون](https://fintech.global/2026/03/26/adonis-bags-40m-to-transform-ai-revenue-cycle-management/)، [AKASA](https://akasa.com/press/denials-area-of-focus-revenue-cycle-automation)
- LinkedIn: [Closely benchmarks](https://blog.closelyhq.com/linkedin-engagement-rate-benchmarks-by-industry/)، [Hootsuite healthcare 2025](https://blog.hootsuite.com/healthcare-social-media-benchmarks/)، [Usevisuals carousel benchmarks](https://usevisuals.com/blog/linkedin-carousel-engagement-rate-benchmarks)
- مراجعة الخدمات السابقة: `docs/service_review.md` (مصادر إضافية عن NPHIES وCHI والاستضافة)
