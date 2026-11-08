"""Rebuild the proposed commercial model. No application configuration is changed."""
from __future__ import annotations
import json, math
from pathlib import Path
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.workbook.properties import CalcProperties

ROOT=Path(__file__).parent
FX=3.75; HOURS=730; PARTNER=.30; CONTINGENCY=.30
RATES={'ocpu':.01,'memory':.0015,'disk':.0255,'vpu':.0017,'gpu':2.0,'llm_in':.30,'llm_out':2.50}
CATEGORIES=[
 dict(name='عيادة أو مستوصف صغير',sites=1,units=10000,recovery_units=500,seats=5,pa=900,claims=1200,pair=1600,recovery=1800,insights=500,documentation=700,full=3200,api_setup=3000,full_setup=8000,over=.08,recovery_over=.40),
 dict(name='مجمع طبي متوسط',sites=1,units=40000,recovery_units=2000,seats=12,pa=1800,claims=2400,pair=3200,recovery=3500,insights=1000,documentation=1400,full=6500,api_setup=6000,full_setup=15000,over=.06,recovery_over=.30),
 dict(name='مستشفى متوسط',sites=1,units=150000,recovery_units=10000,seats=30,pa=5000,claims=6500,pair=9000,recovery=9000,insights=2500,documentation=3500,full=18000,api_setup=15000,full_setup=40000,over=.04,recovery_over=.20),
 dict(name='مستشفى كبير أو مجموعة',sites=3,units=500000,recovery_units=30000,seats=80,pa=12000,claims=16000,pair=22000,recovery=20000,insights=5000,documentation=8000,full=40000,api_setup=30000,full_setup=80000,over=.025,recovery_over=.15),
]
# Resource sizes are unbenchmarked planning assumptions, not capacity or response-time promises.
HOSTING=[
 ('Prior Auth فقط',2,4,50,10),('Claims فقط',2,4,50,10),
 ('Prior Auth وClaims معا',4,8,100,15),('Recovery دون LLM',4,8,100,25),
 ('Insights فقط',2,4,50,10),('Documentation دون LLM',4,8,100,25),
 ('المنصة الأساسية كاملة دون LLM',8,16,200,45),
]
CONTROLS=[
 ('عقد لكل منشأة مسماة','مطلوب تجاريا','حدد الكيان القانوني والفروع ورقم مقدم الخدمة والخدمات والحصص وتاريخ البداية والنهاية.'),
 ('مفتاح مستقل لكل مستشفى','موجود كأساس','ApiKey.tenant_id ورفض اختلاف tenant_id في /v1/score. لا تعط Exsys مفتاحا عاما لكل العملاء.'),
 ('ربط المفتاح بفرع','موجود كأساس','site_id موجود في المفتاح. يلزم اختبار أن كل endpoint يحترم نطاق الفرع، خصوصا الفحص غير المخزن.'),
 ('إلغاء المفاتيح','موجود','المفتاح قابل للإلغاء. ذاكرة العمال الحالية يمكن أن تؤخر الإلغاء حتى دقيقة.'),
 ('حدود سرعة الطلبات','موجود جزئيا','محدد /v1/score في ذاكرة العملية، وليس عداد فواتير دائم أو حدا شهريا موحدا لكل العمال.'),
 ('تحديد خدمات وصلاحية كل مفتاح','مطلوب للشراكة','أضف scopes صريحة ومدة صلاحية ودوران المفاتيح. الاشتراك الحالي يقيد الخدمات على مستوى المستشفى.'),
 ('سجل استخدام وفوترة دائم','مطلوب','يسجل tenant/site/license/key/service/model_version وعدد البنود ووقت الطلب ونتيجته دون نصوص المريض.'),
 ('حصص شهرية ذرية','مطلوب','الحجز والخصم في قاعدة بيانات أو عداد موزع، وليس عدادا منفصلا في كل worker. حد حجم الطلب وعدد البنود.'),
 ('منع تكرار الفوترة','مطلوب','Idempotency key مع بصمة payload/version. إعادة المحاولة لنفس التحليل لا تنشئ فاتورة ثانية.'),
 ('هوية مصدر المستشفى','مطلوب بحسب طريقة الربط','شهادة mTLS أو بوابة داخل شبكة المستشفى تحت سيطرتها، مع تسجيل المنشأة وشهادة مصدرة لها. IP وحده غير كاف على سحابة HIS مشتركة.'),
 ('ضمان انتماء البيانات','حد تقني','إذا تحكم الشريك في المفاتيح وكل المدخلات فيمكنه إعادة تسمية بيانات منشأة أخرى. فحص provider_id يحسن الكشف ولا يثبت المصدر بمفرده.'),
 ('لوحة استخدام للمستشفى والمالك','مطلوب','كل طرف يرى استخدام منشأته. نبه للاستهلاك غير المعتاد وتعدد المنشآت أو مصادر الاتصال.'),
 ('أحكام تعاقد ومراجعة','مطلوب','منع إعادة البيع لمنشآت غير مرخصة، كشف العملاء، حق مراجعة، تسوية الاستخدام الزائد، حماية الملكية الفكرية.'),
 ('استقلال HIS عن تعطل التوقع','مطلوب في التكامل','تعطل الترخيص أو انتهاء المهلة يعطل توصية التوقع فقط، مع استمرار HIS في مساره المعتاد.'),
]
SOURCES=[
 ('Oracle A1 OCPU وذاكرة','https://www.oracle.com/ca-en/cloud/compute/arm/','0.01 USD/OCPU-hour و0.0015 USD/GB-hour. تجاهل الحصص المجانية في الميزانية.'),
 ('Oracle قائمة أسعار رسمية','https://www.oracle.com/cloud/price-list/','SKUs: B93297, B93298, B91961, B91962, B95909. لقطة API الرسمية محفوظة بجوار الملف.'),
 ('Oracle مناطق السعودية','https://www.oracle.com/cloud/public-cloud-regions/','الرياض وجدة. يلزم التحقق من توافر الشكل والحصة واتفاقية معالجة البيانات قبل التعاقد.'),
 ('AWS Lightsail للمقارنة فقط','https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-bundles.html','4GB: 24 USD/month و8GB: 44 USD/month. ليس عرض استضافة سعودية معتمدة.'),
 ('AWS المنطقة السعودية المعلنة','https://www.aboutamazon.com/news/aws/aws-cloud-region-saudi-arabia','الإعلان الحالي يستهدف ديسمبر 2026. لا نفترض جاهزية خدمة أو سعر سعودي منها في 7 نوفمبر.'),
 ('Google أسعار API النصي','https://ai.google.dev/gemini-api/docs/pricing#gemini-2.5-flash','مثال مالي فقط: 0.30 input و2.50 output USD/1M tokens بما فيها thinking. توجد إحالة تلقائية معلنة في 1 ديسمبر 2026؛ أعد التسعير قبل الاستخدام.'),
 ('OWASP فحص هوية المورد','https://owasp.org/API-Security/editions/2023/en/0xa1-broken-object-level-authorization/','يجب فرض الصلاحيات على الموارد في الخادم. المفتاح لا يثبت مصدر البيانات الطبي بمفرده.'),
 ('SDAIA نقل البيانات','https://dgp.sdaia.gov.sa/wps/portal/pdp/knowledgecenter/','مكان الإقامة وLLM والنسخ واللوجات والعقود يحتاجون مراجعة منفصلة. وجود سيرفر سعودي لا يساوي اعتمادا كاملا.'),
]

def calc_host(row):
 name,cpu,ram,disk,other=row
 compute=HOURS*(cpu*RATES['ocpu']+ram*RATES['memory'])
 storage=disk*(RATES['disk']+10*RATES['vpu'])
 usd=compute+storage+other
 return dict(service=name,ocpu=cpu,ram_gb=ram,disk_gb=disk,compute_usd=round(compute,4),storage_usd=round(storage,4),other_allowance_usd=other,total_usd=round(usd,4),total_sar=round(usd*FX,2),budget_with_reserve_sar=math.ceil(usd*FX*(1+CONTINGENCY)))
HOST_RESULTS=[calc_host(r) for r in HOSTING]
PRICES=[dict(c,net_pair=round(c['pair']*(1-PARTNER),2),net_recovery=round(c['recovery']*(1-PARTNER),2),net_full=round(c['full']*(1-PARTNER),2),net_pa=round(c['pa']*(1-PARTNER),2),net_claims=round(c['claims']*(1-PARTNER),2)) for c in CATEGORIES]
TOKEN_PER_CASE=(8000*RATES['llm_in']+2000*RATES['llm_out'])/1_000_000*FX*3
model={'date':'2026-11-07','currency':'SAR','taxes':'excluded','commercial_prices':'negotiation proposals, not surveyed market averages','fx_assumption':FX,'month_hours':HOURS,'partner_discount':PARTNER,'reserve':CONTINGENCY,'retail_and_net':PRICES,'hosting':HOST_RESULTS,'llm_example_sar_per_case_with_reserve':TOKEN_PER_CASE,'gpu_reference_sar_month':HOURS*RATES['gpu']*FX,'notes':['Single-instance reference architecture; local database included on VM. No HA, managed DB, cross-region DR, 24/7 operations, SLA, or capacity guarantees.','Hosting does not include support labor, regulatory review, penetration testing, data migration, custom training, OCR or speech processing.','Full RCM refers to the five Teriaq modules, not a replacement HIS, live NPHIES gateway, payment system, or full accounting ledger.','Claims probability is currently hidden by the code gate trained_on_real_claims(). Commercial ML prediction requires implementation, real claims training and independent evaluation.','A monthly subscription is not a promise to recover money. Payer acceptance is not cash collection.']}
(ROOT/'pricing_model.json').write_text(json.dumps(model,ensure_ascii=False,indent=2)+'\n')
wb=Workbook();wb.remove(wb.active);wb.calculation=CalcProperties(calcId=191029,fullCalcOnLoad=True)
NAVY='123B42';TEAL='007F7B';BLUE='E7F3FF';GREY='EFF3F5'
def sheet(name,headers):
 ws=wb.create_sheet(name);ws.sheet_view.rightToLeft=True;ws.freeze_panes='B2';ws.append(headers);ws.auto_filter.ref=f'A1:{__import__("openpyxl").utils.get_column_letter(len(headers))}1'
 for c in ws[1]:c.font=Font(name='Arial',color='FFFFFF',bold=True);c.fill=PatternFill('solid',fgColor=NAVY);c.alignment=Alignment(horizontal='right',vertical='center',wrap_text=True)
 ws.row_dimensions[1].height=40
 return ws
def finish(ws,widths):
 from openpyxl.utils import get_column_letter
 for i,w in enumerate(widths,1):ws.column_dimensions[get_column_letter(i)].width=w
 for row in ws.iter_rows(min_row=2):
  for c in row:c.font=Font(name='Arial',size=11,color='123B42');c.alignment=Alignment(vertical='top',wrap_text=True)
  ws.row_dimensions[row[0].row].height=42
 ws.sheet_properties.pageSetUpPr.fitToPage=True;ws.page_setup.orientation='landscape';ws.page_setup.paperSize=ws.PAPERSIZE_A3;ws.page_setup.fitToWidth=1;ws.page_setup.fitToHeight=0
 for row in ws.iter_rows(min_row=2):
  for c in row:
   if c.data_type=='f':c.fill=PatternFill('solid',fgColor=GREY)
 return ws
intro=sheet('ابدأ هنا',['الموضوع','المعنى'])
for row in [
 ('نوع الملف','اقتراح تفاوضي بتاريخ 7 نوفمبر 2026. الأرقام لا تمثل دراسة أسعار سوق أو عرض مورد ملزم.'),
 ('مقترح EXSYS','خصم شريك 30% من الترخيص الشهري إذا تولى البيع والتحصيل والدعم الأولي. التهيئة والاستضافة وAI منفصلة.'),
 ('التجربة','15,000 ريال، 6 أسابيع من استلام بيانات صالحة، منشأة واحدة وتقييم PA وجاهزية Claims. ليس وعد دقة أو خفض رفض. خصم 7,500 من تنفيذ الإنتاج عند التعاقد خلال 30 يوما.'),
 ('ربط HIS المشترك','20,000 ريال مرة واحدة لموصل EXSYS القياسي الموثق، ثم تهيئة لكل منشأة حسب نطاقها. الواجهات الخاصة وSSO وmTLS والتدقيق لها نطاق عمل مكتوب.'),
 ('المواقع المرخصة','الفئات الثلاث الأولى تشمل منشأة وموقعا واحدا. الفئة الكبيرة تشمل حتى 3 مواقع أو منشآت مسماة بعقد واحد، مع tenant ومفتاح مستقلين لكل كيان. الزيادة عرض مستقل.'),
 ('حدود الباقات','البنود التحليلية وعمليات الاسترداد والمقاعد حدود مقترحة. حجم الذاكرة والضغط الفعلي تحدد البنية بعد القياس.'),
 ('ما لا يشمله السعر','الضريبة، الاستضافة المخصصة، SLA على مدار الساعة، AI/OCR/الصوت، جمع بيانات أو تشغيل فريق تحصيل، ترحيل كبير، وتكاملات خارج النطاق.'),
 ('الـClaims الآن','فحص القواعد موجود، لكن نسبة خطر ML مخفية بالبوابة الحالية. إعداد تدريب حقيقي وتحقق قبل بيع التنبؤ كخدمة ناضجة.'),
 ('دليل الألوان','الخلايا الزرقاء مدخلات قابلة للتعديل. الرمادية نتائج معادلات. افتح في Excel أو LibreOffice لإعادة الحساب.'),
 ('حماية الشراكة','لا يوجد ضمان 100% لإثبات مصدر المرضى إذا تحكم الوسيط بكل المدخلات. يلزم هوية موثوقة من المستشفى وعدادات وعقد وحق مراجعة.'),
 ('التشغيل الكامل','الباقة الكاملة تعني الوحدات الخمس الحالية؛ ليست تكاملا تلقائيا جاهزا لكل HIS أو إرسال نفيس مباشر أو نظام حسابات مستشفى كامل.')]:intro.append(row)
finish(intro,[27,125])
ws=sheet('الافتراضات',['الافتراض','القيمة','التفسير'])
inputs=[('SAR لكل USD',FX,'فرضية تحويل. أسعار Oracle المحلية والفاتورة قد تختلف قليلا.'),('ساعات الشهر',HOURS,'تشغيل دائم، متوسط 730 ساعة.'),('خصم الشريك',PARTNER,'من الترخيص الشهري قبل الضريبة.'),('احتياط الاستضافة',CONTINGENCY,'ليس تكلفة مورد فعلية.'),('A1 OCPU USD/hour',RATES['ocpu'],'معدل مدفوع، لا نفترض حصصا مجانية.'),('A1 GB RAM USD/hour',RATES['memory'],'ذاكرة فقط.'),('Block GB USD/month',RATES['disk'],'سعة التخزين.'),('VPU GB USD/month',RATES['vpu'],'كل وحدة أداء؛ اختر 10 للوضع المتوازن.'),('ساعة عمل داخلية SAR',150,'افتراض لتقدير تكلفة وقتك وليس سعر سوق موثق.'),('LLM input USD/1M',RATES['llm_in'],'مثال Gemini 2.5 Flash النصي. راجع تغيير 1 ديسمبر.'),('LLM output USD/1M',RATES['llm_out'],'يشمل billable thinking tokens.'),('GPU A10 USD/hour',RATES['gpu'],'مرجع وحدة GPU فقط؛ لا يثبت توفرها في منطقة أو حصة بعينها.')]
for x in inputs:ws.append(x)
finish(ws,[32,22,85])
for r in range(2,14):ws.cell(r,2).fill=PatternFill('solid',fgColor=BLUE)
for r in (4,5):ws.cell(r,2).number_format='0%'
ws=sheet('أسعار العميل',['الفئة','بنود prediction بالشهر','بنود رفض جديدة بالشهر','مقاعد RCM','PA فقط','Claims فقط','الخدمتان معا','Recovery فقط','Insights فقط','Documentation أساسي','الباقة الكاملة','تهيئة API للمنشأة','تهيئة RCM كامل','بند تحليل زائد','بند رفض زائد','المواقع المرخصة'])
for c in CATEGORIES:ws.append([c[k] for k in ('name','units','recovery_units','seats','pa','claims','pair','recovery','insights','documentation','full','api_setup','full_setup','over','recovery_over','sites')])
finish(ws,[30,20,23,16]+[20]*12)
for row in ws.iter_rows(min_row=2):
 for c in row[1:]:c.fill=PatternFill('solid',fgColor=BLUE);c.number_format='#,##0.00'
ws=sheet('ميزانية إنتاج',['الفئة','API حد تخطيطي منخفض','API حد تخطيطي أعلى','RCM حد تخطيطي منخفض','RCM حد تخطيطي أعلى','ما يشمله الافتراض'])
for name,api_low,api_high,full_low,full_high in [
 ('عيادة أو مستوصف صغير',500,1000,1000,2000),('مجمع طبي متوسط',800,1800,1500,3000),
 ('مستشفى متوسط',1500,3500,2500,6000),('مستشفى كبير أو مجموعة',3000,8000,5000,12000)]:
 ws.append([name,api_low,api_high,full_low,full_high,'مخصص داخلي تقديري لموارد وDB ونسخ ومراقبة. ليس عرض مورد أو SLA أو قياس حمل. لا يشمل GPU أو دعم بشري 24/7.'])
finish(ws,[30,26,26,26,26,100])
for row in ws.iter_rows(min_row=2):
 for cell in row[1:5]:cell.fill=PatternFill('solid',fgColor=BLUE)
ws=sheet('صافي EXSYS',['الفئة','PA لك','Claims لك','الخدمتان لك','Recovery لك','الباقة الكاملة لك','هامش الشريك للباقة','عائدك سنويا للباقة'])
for r,c in enumerate(CATEGORIES,2):
 ws.append([c['name'],f"='أسعار العميل'!E{r}*(1-'الافتراضات'!$B$4)",f"='أسعار العميل'!F{r}*(1-'الافتراضات'!$B$4)",f"='أسعار العميل'!G{r}*(1-'الافتراضات'!$B$4)",f"='أسعار العميل'!H{r}*(1-'الافتراضات'!$B$4)",f"='أسعار العميل'!K{r}*(1-'الافتراضات'!$B$4)",f"='أسعار العميل'!K{r}-F{r}",f'=F{r}*12'])
finish(ws,[30]+[23]*7)
ws=sheet('الاستضافة',['الخدمة','OCPU','RAM GB','Disk GB','نسخ ولوجات ونقل USD افتراضي','حساب CPU+RAM USD','قرص متوازن USD','الإجمالي USD','الإجمالي SAR','ميزانية مع احتياط SAR'])
for r,(name,cpu,ram,disk,other) in enumerate(HOSTING,2):
 ws.append([name,cpu,ram,disk,other,f"='الافتراضات'!$B$3*(B{r}*'الافتراضات'!$B$6+C{r}*'الافتراضات'!$B$7)",f"=D{r}*('الافتراضات'!$B$8+10*'الافتراضات'!$B$9)",f'=SUM(E{r}:G{r})',f"=H{r}*'الافتراضات'!$B$2",f"=ROUNDUP(I{r}*(1+'الافتراضات'!$B$5),0)"])
finish(ws,[40,14,14,14,29]+[23]*5)
for row in ws.iter_rows(min_row=2):
 for c in row[1:5]:c.fill=PatternFill('solid',fgColor=BLUE)
 for c in row[5:]:c.number_format='#,##0.00'
ws.append(['تنبيه','فرضيات لسيرفر واحد وقاعدة بيانات عليه. لا تشمل تكرارا أو HA أو SLA أو تشغيل فريق أو LLM. ليست نتائج load test أو سعرا لخدمة طبية معتمدة.'])
ws=sheet('AI اختياري',['الفئة','حالات تتطلب AI بالشهر','input tokens للحالة','output tokens للحالة','معامل احتياط','USD للحالة','SAR شهريا'])
for r,c in enumerate(CATEGORIES,2):
 ws.append([c['name'],c['recovery_units'],8000,2000,3,f"=(C{r}*'الافتراضات'!$B$11+D{r}*'الافتراضات'!$B$12)/1000000",f"=B{r}*F{r}*E{r}*'الافتراضات'!$B$2"])
finish(ws,[30]+[25]*6)
for row in ws.iter_rows(min_row=2):
 for c in row[1:5]:c.fill=PatternFill('solid',fgColor=BLUE)
ws.append(['GPU A10 دائم','','','','',f"='الافتراضات'!$B$3*'الافتراضات'!$B$13",f"=F6*'الافتراضات'!$B$2"])
ws.append(['تنبيه','مثال تكلفة نصية وليس اختيار مزود معتمد للبيانات الصحية. tokens إجمالي لكل الحالة عبر كل النداءات. الصوت وOCR والبحث والتخزين والتفكير الإضافي تحتاج قياسا منفصلا.'])
ws=sheet('ربحية الباقة',['الفئة','صافيك الشهري','استضافة تتحملها أنت','ساعات دعم شهرية','تكلفة الدعم','احتياط موديلات','تشغيل وإدارة','AI تتحمله أنت','مجموع التكلفة','المساهمة الشهرية','هامش على صافيك'])
for r,c in enumerate(CATEGORIES,2):
 support=[2,4,10,25][r-2];cloud=[0,0,0,0][r-2];reserve=[200,400,1200,3000][r-2];overhead=[150,250,700,1500][r-2]
 ws.append([c['name'],f"='صافي EXSYS'!F{r}",cloud,support,f"=D{r}*'الافتراضات'!$B$10",reserve,overhead,0,f'=SUM(C{r},E{r}:H{r})',f'=B{r}-I{r}',f'=IFERROR(J{r}/B{r},0)'])
finish(ws,[30]+[23]*10)
for row in ws.iter_rows(min_row=2):
 for col in (3,4,6,7,8):ws.cell(row[0].row,col).fill=PatternFill('solid',fgColor=BLUE)
 ws.cell(row[0].row,11).number_format='0.0%'
ws.append(['تنبيه','الاستضافة وAI صفر افتراضيا لأن الشريك أو العميل يدفعهما منفصلين. لو ضمنتهما في السعر أدخل تكلفتهما. المساهمة ليست صافي ربح بعد الرواتب العامة والضرائب وتكلفة التطوير.'])
ws=sheet('الترخيص و API',['الضابط','الحالة','المطلوب'])
for row in CONTROLS:ws.append(row)
finish(ws,[33,25,120])
ws=sheet('المصادر',['المصدر','الرابط','ما يثبته'])
for row in SOURCES:ws.append(row)
finish(ws,[34,95,95])
for row in ws.iter_rows(min_row=2):row[1].hyperlink=row[1].value
path=ROOT/'teriaq_exsys_pricing_20261107.xlsx';wb.save(path)
# Basic structural verification before handing the workbook to a spreadsheet application for recalculation.
reopened=load_workbook(path);assert len(reopened.sheetnames)==10
for c in PRICES:assert c['net_full']==round(c['full']*.7,2)
for p in ROOT.glob('*'):
 if p.suffix in ('.py','.json'):assert '\u2014' not in p.read_text()
print(json.dumps({'xlsx':str(path),'prices':PRICES,'hosting':HOST_RESULTS,'llm_sar_per_case':TOKEN_PER_CASE,'gpu_sar':model['gpu_reference_sar_month']},ensure_ascii=False,indent=2))
