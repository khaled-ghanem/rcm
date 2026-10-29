/**
 * PayPal's buttons (its JavaScript SDK), loaded only on the booking page and only when there is a fee. The server
 * makes the order and takes the money; the buttons only let the visitor approve the payment in PayPal's window.
 */

export interface PayPalButtonsOptions {
  style?: Record<string, string | number | boolean>;
  createOrder: () => Promise<string>;
  onApprove: (data: { orderID: string }) => Promise<void> | void;
  onCancel?: () => void;
  onError?: (err: unknown) => void;
}
export interface PayPalButtons {
  render: (container: HTMLElement) => Promise<void>;
  close?: () => Promise<void> | void;
  isEligible?: () => boolean;
}
export interface PayPalNamespace {
  Buttons: (options: PayPalButtonsOptions) => PayPalButtons;
}

declare global {
  interface Window { paypal?: PayPalNamespace }
}

let loading: { clientId: string; promise: Promise<PayPalNamespace> } | null = null;

/** The SDK for this client id (one script per page; a test may put window.paypal in place first). */
export function loadPayPal(clientId: string, currency = "USD"): Promise<PayPalNamespace> {
  if (window.paypal) return Promise.resolve(window.paypal);
  if (loading?.clientId === clientId) return loading.promise;
  const params = new URLSearchParams({
    "client-id": clientId, currency, intent: "capture", components: "buttons",
    // the order says user_action CONTINUE (the visitor confirms on our page, where the money is taken): PayPal needs
    // commit=false to match, or its window closes after the approval as if the visitor had cancelled
    commit: "false",
    // pay later and Venmo do not fit a small one-off fee
    "disable-funding": "paylater,venmo",
  });
  const promise = new Promise<PayPalNamespace>((resolve, reject) => {
    const script = document.createElement("script");
    script.src = `https://www.paypal.com/sdk/js?${params}`;
    script.async = true;
    script.onload = () => (window.paypal ? resolve(window.paypal) : reject(new Error("paypal")));
    script.onerror = () => { loading = null; script.remove(); reject(new Error("paypal")); };
    document.head.appendChild(script);
  });
  loading = { clientId, promise };
  return promise;
}
