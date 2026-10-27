import { useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type RefObject } from "react";
import { useLocation } from "react-router-dom";
import { getSiteSettings, type SiteSettings } from "./api/client";

// the public site's settings come from the server's environment once per page load
let siteOnce: Promise<SiteSettings | null> | null = null;
/** Forget the fetched settings (tests, where each case stubs its own server). */
export const forgetSiteSettings = () => { siteOnce = null; };

/** The site's links and booking settings: undefined while they come, null when the server cannot be reached. */
export function useSiteSettings(): SiteSettings | null | undefined {
  const [site, setSite] = useState<SiteSettings | null | undefined>(undefined);
  useEffect(() => {
    let live = true;
    siteOnce ??= getSiteSettings().catch(() => null);
    siteOnce.then((s) => { if (live) setSite(s); });
    return () => { live = false; };
  }, []);
  return site;
}

/** An open/closed menu that closes on a click outside it, on Escape (focus back on its button) and on navigation. */
export function usePopover<T extends HTMLElement = HTMLDivElement>(): {
  open: boolean;
  setOpen: (v: boolean | ((o: boolean) => boolean)) => void;
  box: RefObject<T>;
  button: RefObject<HTMLButtonElement>;
} {
  const [open, setOpen] = useState(false);
  const box = useRef<T>(null);
  const button = useRef<HTMLButtonElement>(null);
  const { pathname, search } = useLocation();
  useEffect(() => setOpen(false), [pathname, search]);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        button.current?.focus();
      }
    };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", away);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);
  return { open, setOpen, box, button };
}

/** True once the page has scrolled past `offset` pixels (the header turns solid over the hero). */
export function useScrolled(offset = 24): boolean {
  const [scrolled, setScrolled] = useState(false);
  useEffect(() => {
    const read = () => setScrolled(window.scrollY > offset);
    read();
    window.addEventListener("scroll", read, { passive: true });
    return () => window.removeEventListener("scroll", read);
  }, [offset]);
  return scrolled;
}

const reducedMotion = () =>
  typeof window !== "undefined" && typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/**
 * Sections fade in as they reach the screen. Elements with `.reveal` inside `root` get `.is-in` once seen; without
 * IntersectionObserver (tests, old browsers) or with reduced motion they are shown at once.
 */
export function useReveal(root: RefObject<HTMLElement>): void {
  useEffect(() => {
    const el = root.current;
    if (!el) return;
    const items = Array.from(el.querySelectorAll<HTMLElement>(".reveal"));
    if (typeof IntersectionObserver === "undefined" || reducedMotion()) {
      items.forEach((i) => i.classList.add("is-in"));
      return;
    }
    const seen = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        if (entry.isIntersecting) {
          entry.target.classList.add("is-in");
          seen.unobserve(entry.target);
        }
      }
    }, { rootMargin: "0px 0px -8% 0px", threshold: 0.08 });
    items.forEach((i) => seen.observe(i));
    // sections that appear later (a step added once the server's settings arrive) fade in too
    const added = new MutationObserver((changes) => {
      for (const change of changes) {
        change.addedNodes.forEach((node) => {
          if (!(node instanceof HTMLElement)) return;
          const fresh = [node, ...Array.from(node.querySelectorAll<HTMLElement>(".reveal"))]
            .filter((e) => e.classList.contains("reveal") && !e.classList.contains("is-in"));
          fresh.forEach((e) => seen.observe(e));
        });
      }
    });
    added.observe(el, { childList: true, subtree: true });
    return () => { seen.disconnect(); added.disconnect(); };
  }, [root]);
}

/** A looping step counter for the animated vignettes (0..steps-1); with reduced motion it rests on the last step. */
export function useTicker(steps: number, ms: number, hold = 0): number {
  const [tick, setTick] = useState(() => (reducedMotion() ? steps - 1 : 0));
  useEffect(() => {
    if (reducedMotion()) return;
    let n = 0;
    let timer: number;
    const next = () => {
      n = (n + 1) % steps;
      setTick(n);
      timer = window.setTimeout(next, n === steps - 1 ? ms + hold : ms);
    };
    timer = window.setTimeout(next, ms);
    return () => window.clearTimeout(timer);
  }, [steps, ms, hold]);
  return tick;
}

/** Arrow keys, Home and End move between the items of an open menu (role="menuitem"), as a menu promises. */
export function menuKeys(e: ReactKeyboardEvent<HTMLElement>): void {
  const items = Array.from(e.currentTarget.querySelectorAll<HTMLElement>('[role="menuitem"]'));
  if (!items.length) return;
  const at = items.indexOf(document.activeElement as HTMLElement);
  const go = (n: number) => {
    e.preventDefault();
    items[(n + items.length) % items.length].focus();
  };
  if (e.key === "ArrowDown") go(at + 1);
  else if (e.key === "ArrowUp") go(at < 0 ? items.length - 1 : at - 1);
  else if (e.key === "Home") go(0);
  else if (e.key === "End") go(items.length - 1);
}

/** On opening, focus goes to the menu's first item (keyboard users land inside it). */
export function useFocusFirst(open: boolean, box: RefObject<HTMLElement>): void {
  useEffect(() => {
    if (open) box.current?.querySelector<HTMLElement>('[role="menuitem"]')?.focus();
  }, [open, box]);
}
