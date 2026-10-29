/** Leave the app for another page (a payment's checkout, a hospital's sign-in). One place, so tests can stand in. */
export function goTo(url: string): void {
  window.location.assign(url);
}
