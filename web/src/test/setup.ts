import "@testing-library/jest-dom/vitest";

// jsdom has no scrolling; the app scrolls to the top on every new page
window.scrollTo = (() => {}) as typeof window.scrollTo;

// the app starts in Arabic; the tests read the English wording, so each one starts with English chosen
beforeEach(() => {
  window.localStorage.setItem("rcm.lang", "en");
});
