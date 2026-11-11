import type { Lang } from "../../shared/api/client";

/**
 * The privacy policy and the terms of the public site (the website, booking a meeting, the demo), in both languages.
 * "{email}" becomes the contact address (VITE_CONTACT_EMAIL, site.config.ts). The site is static on Cloudflare Pages:
 * bookings are a free Google Calendar booking page, visits are counted by Cloudflare Web Analytics, and nothing is
 * paid (docs/DECISIONS.md, 2026-11-10). Google's consent screen of the old booking service still links here until
 * step 3.4 removes that service (docs/OPERATIONS.md).
 * Keep the two languages section for section (a test checks); change UPDATED with any change of substance.
 */
export const UPDATED = "2026-11-11";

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
          "Your name and work e-mail, and anything else you choose to enter on the booking page, such as your organization, your role or what you would like to see.",
          "The time you chose.",
        ],
        p: ["The booking page is Google's. You type there, not on our site: what you enter goes to Google, which keeps it under its own privacy policy and adds the meeting to Teriaq's Google Calendar. The website itself does not receive or store it."],
      },
      {
        h: "Why we use it",
        li: [
          "To hold the meeting at the time you chose.",
          "To talk with you about Teriaq and, after the meeting, send you a demo key.",
        ],
        p: ["We do not sell your data and do not use it for advertising."],
      },
      {
        h: "Who else sees it",
        li: [
          "Google: the booking page is a Google Calendar page. Google receives what you enter there, adds the meeting to Teriaq's Google Calendar and sends you the confirmation, under Google's own privacy policy. When you open our booking page, your browser loads it directly from Google.",
          "Cloudflare: it serves this website (Cloudflare Pages) and counts visits (Cloudflare Web Analytics), under its own privacy policy. To deliver a page it handles technical data about your request, such as your IP address.",
        ],
      },
      {
        h: "The demo",
        p: ["The demo, at demo.teriaqhealth.com, holds synthetic data only. Never enter real patient information in it. A demo key is personal and stops working when it expires or is revoked."],
      },
      {
        h: "Your browser",
        p: [
          "The site remembers your language choice in your browser. We set no advertising or tracking cookies. The Google booking page, where it is shown on our site, is Google's and may set its own cookies.",
          "To know how many people visit and which pages they read, the site uses Cloudflare Web Analytics. It counts visits without cookies and without building personal profiles of visitors.",
          "If you write to us on WhatsApp, the conversation goes through WhatsApp under its own terms, and we keep only what we need to answer you.",
        ],
      },
      {
        h: "How long we keep it",
        p: ["We keep your booking details while we follow up on the meeting. You can ask us to delete them at any time."],
      },
      { h: "Your choices", p: ["Write to {email} to see, correct or delete your details, or to stop hearing from us."] },
      { h: "Changes", p: ["When we change this policy, we update the date at the top of the page."] },
    ],
    ar: [
      { h: "من نحن", p: ["ترياق (Teriaq) تبني أدوات ذكاء اصطناعي لدورة الإيرادات في المستشفيات. للتواصل بشأن بياناتك راسلنا على {email}."] },
      {
        h: "ما نجمعه عند الحجز",
        li: [
          "اسمك وبريدك الإلكتروني للعمل، وأي شيء آخر تختار أن تكتبه في صفحة الحجز، مثل الجهة التي تتبعها أو منصبك أو ما تود أن تراه.",
          "الموعد الذي اخترته.",
        ],
        p: ["صفحة الحجز تابعة لـ Google. تكتب فيها هناك لا في موقعنا: ما تكتبه يصل إلى Google التي تحتفظ به وفق سياسة الخصوصية الخاصة بها، وتضيف اللقاء إلى تقويم Google الخاص بترياق. أما الموقع نفسه فلا يستلم ما تكتبه ولا يخزنه."],
      },
      {
        h: "لماذا نستخدمها",
        li: [
          "لعقد اللقاء في الموعد الذي اخترته.",
          "للتواصل معك بشأن ترياق، وإرسال مفتاح العرض التجريبي بعد اللقاء.",
        ],
        p: ["لا نبيع بياناتك ولا نستخدمها في الإعلانات."],
      },
      {
        h: "من يطّلع عليها غيرنا",
        li: [
          "Google: صفحة الحجز هي صفحة من تقويم Google. تستلم Google ما تكتبه فيها، وتضيف اللقاء إلى تقويم Google الخاص بترياق، وترسل إليك التأكيد، وذلك وفق سياسة الخصوصية الخاصة بها. وعندما تفتح صفحة الحجز في موقعنا يحمّلها متصفحك من Google مباشرة.",
          "Cloudflare: تقدّم هذا الموقع (Cloudflare Pages) وتعدّ الزيارات (Cloudflare Web Analytics) وفق سياسة الخصوصية الخاصة بها. ولتسليم الصفحة تعالج بيانات تقنية عن طلبك، مثل عنوان IP.",
        ],
      },
      {
        h: "العرض التجريبي",
        p: ["العرض التجريبي على demo.teriaqhealth.com يحتوي على بيانات تجريبية فقط، فلا تُدخل فيه أي بيانات مرضى حقيقية. مفتاح العرض شخصي، ويتوقف عند انتهاء مدته أو إلغائه."],
      },
      {
        h: "متصفحك",
        p: [
          "يتذكر الموقع اختيارك للغة في متصفحك. لا نضع ملفات تعريف ارتباط للإعلانات أو التتبع. وصفحة الحجز من Google حيث تظهر في موقعنا، وقد تضع ملفات تعريف ارتباط خاصة بها.",
          "لنعرف عدد الزوار والصفحات التي يقرؤونها يستخدم الموقع Cloudflare Web Analytics، وهي تعدّ الزيارات دون ملفات تعريف ارتباط ودون بناء ملفات شخصية للزوار.",
          "إذا راسلتنا على واتساب، تمر المحادثة عبر واتساب وفق شروطه، ولا نحتفظ إلا بما نحتاجه للرد عليك.",
        ],
      },
      {
        h: "مدة الاحتفاظ",
        p: ["نحتفظ ببيانات حجزك طوال متابعتنا للقاء. ويمكنك أن تطلب حذفها في أي وقت."],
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
          "The session is free. You book it on a Google Calendar booking page, which Google runs under its own terms and privacy policy. It is a private online session with Teriaq's team at the time you chose.",
          "If you cannot attend, write to us at least 24 hours before the meeting and we will move it.",
          "If we cannot hold the meeting, we offer you another time.",
        ],
      },
      {
        h: "The demo",
        li: [
          "After the meeting we may give you a key to the demo at demo.teriaqhealth.com. It is for you only, works until the date we tell you and may be revoked.",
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
          "الجلسة مجانية. تحجزها عبر صفحة حجز في تقويم Google تديرها Google وفق شروطها وسياسة الخصوصية الخاصة بها. وهي جلسة خاصة عبر الإنترنت مع فريق ترياق في الموعد الذي اخترته.",
          "إذا تعذّر حضورك فراسلنا قبل اللقاء بـ 24 ساعة على الأقل، وننقل موعدك.",
          "إذا تعذّر علينا عقد اللقاء عرضنا عليك موعداً آخر.",
        ],
      },
      {
        h: "العرض التجريبي",
        li: [
          "قد نمنحك بعد اللقاء مفتاحاً للعرض التجريبي على demo.teriaqhealth.com وهو لك وحدك، ويعمل حتى التاريخ الذي نخبرك به، ويجوز لنا إلغاؤه.",
          "يحتوي العرض على بيانات تجريبية فقط، فلا ترفع فيه بيانات مرضى حقيقية. يُعاد العرض إلى حالته الأولى كل ليلة، ويُحذف ما تفعله فيه.",
        ],
      },
      { h: "الاستخدام العادل", p: ["لا تحاول تعطيل الموقع أو العرض أو إغراقهما بالطلبات أو تجاوز حمايتهما، ولا تحجز مواعيد لا تنوي حضورها."] },
      { h: "بلا ضمانات", p: ["نحرص على أن يبقى الموقع والعرض متاحين وصحيحين، لكننا نقدّمهما كما هما دون ضمانات. ترياق يساند قرارات فريقك ولا يحل محلها."] },
      { h: "التواصل", p: ["لأي سؤال عن هذه الشروط: {email}."] },
    ],
  },
};
