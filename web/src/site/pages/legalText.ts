import type { Lang } from "../../shared/api/client";

/**
 * The privacy policy and the terms of the public site (the website, booking a meeting, the demo), in both languages.
 * Google's consent screen links to them (docs/OPERATIONS.md, "Booking service (the landing site)"). "{email}" becomes the contact address (VITE_CONTACT_EMAIL, site.config.ts).
 * Keep the two languages section for section (a test checks); change UPDATED with any change of substance.
 */
export const UPDATED = "2026-10-27";

export interface LegalSection {
  h: string;
  p?: string[];
  li?: string[];
}
export interface LegalDoc {
  lede: Record<Lang, string>;
  sections: Record<Lang, LegalSection[]>;
}

export const PRIVACY: LegalDoc = {
  lede: {
    en: "This policy covers Teriaq's website, booking a meeting with us and the demo. Hospitals that subscribe to the platform are covered by their own agreement with us.",
    ar: "تغطي هذه السياسة موقع ترياق، وحجز لقاء معنا، والعرض التجريبي. أما المستشفيات المشتركة في المنصة فتحكمها اتفاقيتها الخاصة معنا.",
  },
  sections: {
    en: [
      { h: "Who we are", p: ["Teriaq (ترياق) builds AI tools for the hospital revenue cycle. To reach us about your data, write to {email}."] },
      {
        h: "What we collect when you book",
        li: [
          "Your name, work e-mail and organization, and, if you give them, your role and what you would like to see.",
          "The time you chose, your time zone and the language of the page.",
          "For a paid booking: the payment's status, amount and PayPal reference numbers. Your card or PayPal account details are entered with PayPal and never reach us.",
        ],
      },
      {
        h: "Why we use it",
        li: [
          "To keep your time, create the meeting and send you the invitation.",
          "To talk with you about Teriaq and, after the meeting, send you a demo key.",
          "To keep a record of payments.",
        ],
        p: ["We do not sell your data and do not use it for advertising."],
      },
      {
        h: "Who else sees it",
        li: [
          "Google: the meeting is created in Teriaq's Google Calendar with a Google Meet link, and Google e-mails you the invitation, which carries your name and e-mail.",
          "PayPal: it processes the payment under its own privacy statement.",
          "Amazon Web Services: our hosting provider, which stores the booking record for us on servers in the United States.",
        ],
      },
      {
        h: "Google user data",
        p: [
          "The booking service connects only to Teriaq's own Google Calendar, to see when Teriaq's team is busy and to add the meetings it books. You never sign in with Google on our site, and we never access your Google account.",
          "Teriaq's use of information received from Google APIs adheres to the Google API Services User Data Policy, including the Limited Use requirements.",
        ],
      },
      {
        h: "The demo",
        p: ["The demo holds synthetic data only. Never enter real patient information in it. A demo key is personal and stops working when it expires or is revoked."],
      },
      {
        h: "Your browser",
        p: [
          "The site remembers your language choice in your browser. We use no advertising or tracking cookies. PayPal's buttons may set their own cookies while you pay.",
          "To know which pages are read and where visitors come from, the site counts page views as daily totals per page and source (a campaign's name or the referring site). Nothing that identifies you is kept: no address, no browser details, no cookie. If your browser asks sites not to track you, the page is not counted.",
          "If you write to us on WhatsApp, the conversation goes through WhatsApp under its own terms, and we keep only what we need to answer you.",
        ],
      },
      {
        h: "How long we keep it",
        p: ["We keep booking records while we follow up on the meeting, and payment records for as long as the law requires. You can ask us to delete your details at any time; records we must keep by law are kept for that purpose only."],
      },
      { h: "Your choices", p: ["Write to {email} to see, correct or delete your details, or to stop hearing from us."] },
      { h: "Changes", p: ["When we change this policy, we update the date at the top of the page."] },
    ],
    ar: [
      { h: "من نحن", p: ["ترياق (Teriaq) تبني أدوات ذكاء اصطناعي لدورة الإيرادات في المستشفيات. للتواصل بشأن بياناتك راسلنا على {email}."] },
      {
        h: "ما نجمعه عند الحجز",
        li: [
          "اسمك وبريدك الإلكتروني للعمل والجهة التي تتبعها، ومنصبك وما تود أن تراه إن ذكرتهما.",
          "الموعد الذي اخترته، ومنطقتك الزمنية، ولغة الصفحة.",
          "في الحجز المدفوع: حالة الدفع ومبلغه وأرقامه المرجعية لدى PayPal. أما بيانات بطاقتك أو حسابك في PayPal فتُدخلها لدى PayPal ولا تصل إلينا أبداً.",
        ],
      },
      {
        h: "لماذا نستخدمها",
        li: [
          "لحجز موعدك وإنشاء اللقاء وإرسال الدعوة إليك.",
          "للتواصل معك بشأن ترياق، وإرسال مفتاح العرض التجريبي بعد اللقاء.",
          "للاحتفاظ بسجل المدفوعات.",
        ],
        p: ["لا نبيع بياناتك ولا نستخدمها في الإعلانات."],
      },
      {
        h: "من يطّلع عليها غيرنا",
        li: [
          "Google: يُنشأ اللقاء في تقويم Google الخاص بترياق برابط Google Meet، ويرسل Google إليك الدعوة وفيها اسمك وبريدك.",
          "PayPal: يعالج الدفع وفق بيان الخصوصية الخاص به.",
          "Amazon Web Services: مزوّد الاستضافة، ويحفظ سجل الحجز لصالحنا على خوادم في الولايات المتحدة.",
        ],
      },
      {
        h: "بيانات مستخدمي Google",
        p: [
          "تتصل خدمة الحجز بتقويم Google الخاص بترياق وحده، لتعرف أوقات انشغال فريق ترياق ولتضيف اللقاءات التي تحجزها. لا تسجّل الدخول بحساب Google في موقعنا أبداً، ولا نصل إلى حسابك في Google.",
          "يلتزم استخدام ترياق للمعلومات الواردة من واجهات Google البرمجية بسياسة بيانات المستخدمين لخدمات Google API (Google API Services User Data Policy)، بما فيها متطلبات الاستخدام المحدود (Limited Use).",
        ],
      },
      {
        h: "العرض التجريبي",
        p: ["يحتوي العرض التجريبي على بيانات تجريبية فقط، فلا تُدخل فيه أي بيانات مرضى حقيقية. مفتاح العرض شخصي، ويتوقف عند انتهاء مدته أو إلغائه."],
      },
      {
        h: "متصفحك",
        p: [
          "يتذكر الموقع اختيارك للغة في متصفحك. لا نستخدم ملفات تعريف ارتباط للإعلانات أو التتبع، وقد تضع أزرار PayPal ملفاتها الخاصة أثناء الدفع.",
          "لنعرف أي الصفحات تُقرأ ومن أين يأتي الزوار، يعدّ الموقع مرات عرض الصفحات كمجاميع يومية لكل صفحة ومصدر (اسم الحملة أو الموقع الذي جئت منه). لا نحتفظ بشيء يدل عليك: لا عنوان ولا تفاصيل متصفح ولا ملفات تعريف ارتباط. وإذا طلب متصفحك من المواقع عدم تتبعك، فلا تُحسب زيارتك.",
          "إذا راسلتنا على واتساب، تمر المحادثة عبر واتساب وفق شروطه، ولا نحتفظ إلا بما نحتاجه للرد عليك.",
        ],
      },
      {
        h: "مدة الاحتفاظ",
        p: ["نحتفظ بسجلات الحجز طوال متابعتنا للقاء، وبسجلات الدفع للمدة التي يفرضها القانون. يمكنك أن تطلب حذف بياناتك في أي وقت، وما يلزمنا القانون بحفظه لا نستخدمه إلا لهذا الغرض."],
      },
      { h: "اختياراتك", p: ["راسلنا على {email} لتطّلع على بياناتك أو تصححها أو تحذفها، أو لتوقف تواصلنا معك."] },
      { h: "التغييرات", p: ["إذا غيّرنا هذه السياسة حدّثنا التاريخ أعلى الصفحة."] },
    ],
  },
};

export const TERMS: LegalDoc = {
  lede: {
    en: "These terms cover Teriaq's website, booking a meeting with us and the demo. A subscription to the platform has its own agreement.",
    ar: "تغطي هذه الشروط موقع ترياق، وحجز لقاء معنا، والعرض التجريبي. أما الاشتراك في المنصة فله اتفاقيته الخاصة.",
  },
  sections: {
    en: [
      { h: "The site", p: ["The site describes Teriaq's services. It is information, not a promise of results: the insurer always decides a claim."] },
      {
        h: "Booking a meeting",
        li: [
          "The booking fee, when there is one, reserves a private online session with Teriaq's team at the time you chose. It is charged through PayPal only when you confirm the booking.",
          "If you cannot attend, write to us at least 24 hours before the meeting and we will move it or refund the fee.",
          "If we cannot hold the meeting, we offer you another time or refund the fee in full.",
        ],
      },
      {
        h: "The demo",
        li: [
          "After the meeting we may give you a demo key. It is for you only, works until the date we tell you and may be revoked.",
          "The demo holds synthetic data only: do not upload real patient data. It resets every night, and what you do in it is removed.",
        ],
      },
      { h: "Fair use", p: ["Do not try to break, overload or get around the security of the site or the demo, and do not book times you do not mean to keep."] },
      { h: "No guarantees", p: ["We work to keep the site and the demo available and correct, but we provide them as they are, without guarantees. Teriaq supports your team's decisions; it does not replace them."] },
      { h: "Contact", p: ["Questions about these terms: {email}."] },
    ],
    ar: [
      { h: "الموقع", p: ["يعرّف الموقع بخدمات ترياق. ما فيه معلومات وليس وعداً بنتائج، فالقرار في المطالبة يبقى دائماً لشركة التأمين."] },
      {
        h: "حجز لقاء",
        li: [
          "رسوم الحجز، إن وُجدت، تحجز لك جلسة خاصة عبر الإنترنت مع فريق ترياق في الموعد الذي اخترته، ولا تُخصم عبر PayPal إلا عند تأكيدك للحجز.",
          "إذا تعذّر حضورك فراسلنا قبل اللقاء بـ 24 ساعة على الأقل، وننقل موعدك أو نعيد إليك الرسوم.",
          "إذا تعذّر علينا عقد اللقاء عرضنا عليك موعداً آخر أو أعدنا الرسوم كاملة.",
        ],
      },
      {
        h: "العرض التجريبي",
        li: [
          "قد نمنحك بعد اللقاء مفتاح عرض تجريبي. المفتاح لك وحدك، ويعمل حتى التاريخ الذي نخبرك به، ويجوز لنا إلغاؤه.",
          "يحتوي العرض على بيانات تجريبية فقط، فلا ترفع فيه بيانات مرضى حقيقية. يُعاد العرض إلى حالته الأولى كل ليلة، ويُحذف ما تفعله فيه.",
        ],
      },
      { h: "الاستخدام العادل", p: ["لا تحاول تعطيل الموقع أو العرض أو إغراقهما بالطلبات أو تجاوز حمايتهما، ولا تحجز مواعيد لا تنوي حضورها."] },
      { h: "بلا ضمانات", p: ["نحرص على أن يبقى الموقع والعرض متاحين وصحيحين، لكننا نقدّمهما كما هما دون ضمانات. ترياق يساند قرارات فريقك ولا يحل محلها."] },
      { h: "التواصل", p: ["لأي سؤال عن هذه الشروط: {email}."] },
    ],
  },
};
