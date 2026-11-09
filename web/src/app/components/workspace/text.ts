import { useT } from "../../../shared/i18n";
const en = {
  editPolicy: "Review or edit the agreement",
  documentation: "Documentation",
  team: "Team and workspace", privacy: "Privacy and data", owner: "Workspace owner", noOwner: "Ownership has not been assigned yet.",
  teamHint: "One workspace represents your organization. Branch access and clinical responsibilities are assigned separately below.",
  claim: "Assign ownership to me", transfer: "Transfer ownership", target: "New owner account ID", confirm: "Workspace ID", password: "Your current password", mfa: "Authenticator code, if enabled",
  ownershipHint: "The only active administrator can claim ownership. When several administrators exist, Teriaq must assign the first owner. Transfers require an active administrator in this workspace.",
  save: "Save", loading: "Loading", saved: "Saved", error: "The operation could not be completed. Reload and check your permissions and the current request state.",
  policy: "Processing agreement", agreement: "Signed agreement reference", purpose: "Purpose of processing", basis: "Documented legal basis", retention: "Retention period in days",
  legal_obligation: "Legal obligation", contractual_necessity: "Contractual necessity", explicit_consent: "Explicit consent", other_authorized_basis: "Other authorized basis",
  preserve: "Preserve records until", hold: "Legal hold: suspend erasure", training: "Separate authorization to use data for model training", trainingRef: "Training authorization reference",
  fourEyes: "Require a different administrator to approve privacy requests", accepted: "I am authorized to record this agreement on behalf of the organization",
  policyHint: "Record the hospital's approved agreement and retention requirements. This does not replace patient consent when consent is required. A retention period alone does not schedule automatic erasure.",
  requests: "Verified patient requests", newRequest: "Register a request", patient: "Patient identifier used when importing records", reason: "Reason", kind: "Request type", export: "Export a copy", delete: "Erase data",
  requestHint: "Verify the person's identity first. Erasure may be blocked by a legal hold or records that cannot be reliably linked. Completion requires evidence covering backups and processors.",
  subject: "Patient", status: "Status", due: "Response due", actions: "Next action", evidence: "Verification or delivery evidence reference", verify: "Record identity verification", approve: "Approve request", execute: "Execute approved request", download: "Download protected copy", delivery: "Confirm delivery to the verified person", eraseComplete: "Record completion of external erasure",
  external: "I verified relevant backups, storage versions and external processors. Retained backup snapshots must expire first.",
  pending: "Awaiting identity check", verified: "Awaiting independent approval", approved: "Approved, ready to execute", processing: "Processing", export_ready: "Copy ready, awaiting verified delivery", export_partial: "Incomplete copy: needs review", partial: "Incomplete copy: needs review", files_pending: "File erasure needs retry", awaiting_external: "Live records erased, external copies need verification", completed: "Completed", hold_state: "Erasure is blocked", blocked: "Cannot safely execute", export_expired: "Copy expired: approve again", refused: "Refused", in_person: "Verified in person", authorized_hospital_record: "Verified against an authorized hospital record", method: "Identity verification method", close: "Close", cancelled: "Cancelled", stateDetails: "Review the recorded scope before completing the request.",
  usage: "API consumption", used: "Completed service lines", reserved: "Lines being processed", limit: "Monthly limit", unlimited: "Unlimited", provider: "Licensed provider identifier", service: "Service", expires: "Key expires on", keyHint: "Use a separate key per organization, branch and service. A provider identifier binds the key to the registered facility; it cannot prove the origin of falsified patient inputs.", prior_auth: "Prior authorization", claims: "Claim check", expired: "Expired", members: "Active team members",
} as const;
const ar: Record<keyof typeof en, string> = {
  editPolicy: "مراجعة الاتفاق أو تعديله",
  documentation: "التوثيق الطبي",
  team: "الفريق ومساحة العمل", privacy: "الخصوصية والبيانات", owner: "مالك مساحة العمل", noOwner: "لم يتم تعيين مالك حتى الآن.",
  teamHint: "مساحة العمل هي مؤسستك. صلاحيات الفروع والمسؤوليات الطبية تتحدد لكل عضو بشكل منفصل من الجدول بالأسفل.",
  claim: "تعييني مالكًا", transfer: "نقل الملكية", target: "رقم حساب المالك الجديد", confirm: "معرّف مساحة العمل", password: "كلمة مرورك الحالية", mfa: "رمز التحقق إذا كان مفعّلًا",
  ownershipHint: "يمكن للمدير الوحيد النشط تسجيل نفسه مالكًا. عند وجود أكثر من مدير، يلزم تعيين أول مالك بواسطة ترياق. نقل الملكية يكون لمدير نشط في نفس المؤسسة.",
  save: "حفظ", loading: "جارٍ التحميل", saved: "تم الحفظ", error: "تعذر إتمام العملية. حدّث الصفحة وراجع صلاحياتك وحالة الطلب الحالية.",
  policy: "اتفاق معالجة البيانات", agreement: "مرجع الاتفاق الموقّع", purpose: "الغرض من معالجة البيانات", basis: "الأساس النظامي الموثّق", retention: "مدة الاحتفاظ بالأيام",
  legal_obligation: "التزام نظامي", contractual_necessity: "ضرورة تعاقدية", explicit_consent: "موافقة صريحة", other_authorized_basis: "أساس نظامي آخر موثّق",
  preserve: "الاحتفاظ بالسجلات حتى", hold: "تعليق الحذف لالتزام نظامي أو نزاع", training: "تفويض منفصل لاستخدام البيانات في تدريب النماذج", trainingRef: "مرجع تفويض التدريب",
  fourEyes: "اعتماد طلب الخصوصية بواسطة مدير آخر", accepted: "أنا مفوّض بتسجيل هذا الاتفاق نيابة عن المؤسسة",
  policyHint: "سجّل اتفاق المستشفى المعتمد ومتطلبات الاحتفاظ. هذا لا يحل محل موافقة المريض عندما تكون مطلوبة. تسجيل مدة الاحتفاظ وحده لا يشغّل حذفًا تلقائيًا.",
  requests: "طلبات المرضى الموثّقة", newRequest: "تسجيل طلب", patient: "معرّف المريض المستخدم عند رفع البيانات", reason: "السبب", kind: "نوع الطلب", export: "تصدير نسخة", delete: "حذف البيانات",
  requestHint: "تحقق من هوية صاحب الطلب أولًا. قد يمنع الحذف التزام نظامي أو ملفات لا يمكن ربطها بالمريض بدقة. إتمام الحذف يحتاج إثباتًا يشمل النسخ الاحتياطية والجهات المعالجة.",
  subject: "المريض", status: "الحالة", due: "موعد الرد", actions: "الإجراء التالي", evidence: "مرجع إثبات التحقق أو التسليم", verify: "تسجيل التحقق من الهوية", approve: "اعتماد الطلب", execute: "تنفيذ الطلب المعتمد", download: "تنزيل النسخة المحمية", delivery: "تأكيد التسليم لصاحب الطلب بعد التحقق", eraseComplete: "تسجيل اكتمال حذف النسخ الخارجية",
  external: "تحققت من النسخ الاحتياطية وإصدارات الملفات والجهات المعالجة. يجب انتهاء الاحتفاظ بالنسخ الاحتياطية ذات الصلة أولًا.",
  pending: "بانتظار التحقق من الهوية", verified: "بانتظار اعتماد مدير آخر", approved: "معتمد وجاهز للتنفيذ", processing: "جارٍ التنفيذ", export_ready: "النسخة جاهزة وتنتظر التسليم الموثّق", export_partial: "النسخة غير مكتملة وتحتاج مراجعة", partial: "النسخة غير مكتملة وتحتاج مراجعة", files_pending: "حذف الملفات يحتاج إعادة محاولة", awaiting_external: "حُذفت السجلات الحالية وتنتظر مراجعة النسخ الخارجية", completed: "مكتمل", hold_state: "الحذف معلّق", blocked: "لا يمكن التنفيذ بأمان", export_expired: "انتهت صلاحية النسخة وتحتاج اعتمادًا جديدًا", refused: "مرفوض", in_person: "التحقق حضوريًا", authorized_hospital_record: "التحقق بسجل مستشفى معتمد", method: "طريقة التحقق من الهوية", close: "إغلاق", cancelled: "ملغى", stateDetails: "راجع نطاق البيانات المسجّل قبل إتمام الطلب.",
  usage: "استهلاك الـAPI", used: "بنود خدمة مكتملة", reserved: "بنود جارٍ فحصها", limit: "الحد الشهري", unlimited: "غير محدود", provider: "معرّف المنشأة المرخّص لها", service: "الخدمة", expires: "انتهاء صلاحية المفتاح", keyHint: "استخدم مفتاحًا مستقلًا لكل مؤسسة وفرع وخدمة. معرّف المنشأة يربط المفتاح بالمنشأة المسجّلة، لكنه لا يثبت مصدر بيانات مزيّفة يرسلها المتصل.", prior_auth: "الموافقات المسبقة", claims: "فحص المطالبات", expired: "منتهي الصلاحية", members: "أعضاء الفريق النشطون",
};
export type WorkspaceWord = keyof typeof en;
export function useWorkspaceText() { const t = useT(); return (key: WorkspaceWord) => (t.lang === "ar" ? ar : en)[key]; }

/** Show actionable Arabic explanations without exposing server internals or identity values. */
export function workspaceError(error: unknown, arabic: boolean): string | null {
  if (!error || typeof error !== "object" || !("code" in error)) return null;
  const code = String(error.code);
  const messages: Record<string, [string, string]> = {
    workspace_owner_credentials: ["Owner credentials need the platform operator’s audited recovery.", "استعادة دخول مالك مساحة العمل تحتاج تدخلًا مسجّلًا من إدارة ترياق."],
    workspace_owner: ["Ownership must be assigned or transferred before this change.", "يلزم تعيين المالك أو نقل الملكية قبل هذا التغيير."],
    workspace_confirmation: ["Check the workspace ID and your current password.", "راجع معرّف مساحة العمل وكلمة مرورك الحالية."],
    workspace_target: ["Choose an active administrator from this organization.", "اختَر مديرًا نشطًا من نفس المؤسسة."],
    privacy_policy_required: ["Record the approved processing agreement first.", "سجّل اتفاق معالجة البيانات المعتمد أولًا."],
    privacy_four_eyes: ["Another administrator must approve a request you created.", "يلزم أن يعتمد مدير آخر الطلب الذي سجّلته."],
    privacy_policy_conflict: ["The agreement changed. Reload before saving.", "الاتفاق اتغيّر. حدّث الصفحة قبل الحفظ."],
    privacy_retention_hold: ["Erasure is blocked by the organization's retention requirements.", "الحذف معلّق بسبب متطلبات الاحتفاظ الخاصة بالمؤسسة."],
    privacy_coverage: ["Shared or unlinked files need review before this request can be completed.", "توجد ملفات مشتركة أو غير مرتبطة بالمريض تحتاج مراجعة قبل إتمام الطلب."],
    privacy_backups_pending: ["Older backups still contain relevant records. Verify their expiry before completing erasure.", "توجد نسخ احتياطية أقدم من الحذف. راجع انتهاء الاحتفاظ بها قبل تسجيل اكتمال الحذف."],
    privacy_state: ["Reload the request and check that its approval matches the current agreement.", "حدّث الطلب وراجع أن اعتماده مطابق لاتفاق المعالجة الحالي."],
    privacy_identity: ["Verify the person's identity and the identifier used in imported records.", "تحقق من هوية صاحب الطلب ومعرّفه المستخدم في الملفات المرفوعة."],
    privacy_export_expired: ["The copy expired. Approve and generate another copy.", "انتهت صلاحية النسخة. اعتمد الطلب وجهّز نسخة جديدة."],
    api_provider: ["The provider must match the organization registered in its API plan.", "معرّف المنشأة لازم يطابق المنشأة المسجّلة في خطة استخدام الـAPI."],
    api_plan_required: ["Teriaq must register an API allowance for this organization first.", "يلزم تسجيل خطة استخدام الـAPI للمؤسسة بواسطة إدارة ترياق أولًا."],
  };
  return messages[code]?.[arabic ? 1 : 0] ?? null;
}
