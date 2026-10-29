import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { getReferenceOptions, type RefField, type ReferenceOption } from "../../shared/api/client";
import { useAuth } from "../auth";
import { useT } from "../../shared/i18n";
import { Ltr } from "../../shared/components/Common";

export const DEBOUNCE_MS = 250;
const LIMIT = 8;

interface Props {
  id: string;
  field: RefField;
  value: string;
  onChange: (value: string) => void;
  /** Called when the user picks a suggestion (after onChange). */
  onSelect?: (option: ReferenceOption) => void;
  required?: boolean;
  /** Accessible name when no <label htmlFor> points at the input. */
  ariaLabel?: string;
  /** Show the "not in the known list" hint for free text. */
  showHint?: boolean;
}

/** Results for one query; `q` lets us tell whether they describe the text that is in the box now. */
interface Loaded {
  q: string;
  options: ReferenceOption[];
}

/**
 * Searchable name field (ARIA combobox with a listbox popup). Free text is always allowed.
 * If the options endpoint fails or has no name list, it silently behaves as a plain text input.
 */
export function NameCombobox({ id, field, value, onChange, onSelect, required, ariaLabel, showHint = true }: Props) {
  const { token } = useAuth();
  const t = useT();
  const [touched, setTouched] = useState(false);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [unavailable, setUnavailable] = useState(false);
  const seq = useRef(0);

  // Debounced lookup; only after the user interacted, so programmatic values cost no requests.
  useEffect(() => {
    if (!touched || unavailable || !token) return;
    if (loaded?.q === value) return;
    const mine = ++seq.current;
    const timer = window.setTimeout(() => {
      getReferenceOptions(token, field, value, LIMIT)
        .then((r) => {
          if (mine !== seq.current) return;
          if (!Array.isArray(r?.options)) setUnavailable(true);
          else setLoaded({ q: value, options: r.options });
        })
        .catch(() => {
          if (mine === seq.current) setUnavailable(true);
        });
    }, DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [touched, unavailable, token, field, value, loaded?.q]);

  const options = !unavailable && loaded ? loaded.options : [];
  const expanded = open && options.length > 0;
  const listId = `${id}-listbox`;
  const optionId = (i: number) => `${id}-opt-${i}`;
  const text = value.trim();
  const showUnknown =
    showHint && !unavailable && text !== "" && loaded?.q === value && !options.some((o) => o.value === value);

  function choose(o: ReferenceOption) {
    onChange(o.value);
    setLoaded({ q: o.value, options: [o] });
    setOpen(false);
    setActive(-1);
    onSelect?.(o);
  }

  function onKeyDown(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      if (options.length === 0) return;
      e.preventDefault();
      const step = e.key === "ArrowDown" ? 1 : -1;
      setOpen(true);
      setActive((a) => (a < 0 ? (step === 1 ? 0 : options.length - 1) : (a + step + options.length) % options.length));
    } else if (e.key === "Enter") {
      // Only swallow Enter when it picks a suggestion; otherwise the form may submit as usual.
      if (expanded && active >= 0) {
        e.preventDefault();
        choose(options[active]);
      }
    } else if (e.key === "Escape") {
      if (expanded) e.stopPropagation();
      setOpen(false);
      setActive(-1);
    }
  }

  return (
    <div className="combobox">
      <input
        id={id}
        type="text"
        role="combobox"
        dir="auto"
        autoComplete="off"
        required={required}
        aria-label={ariaLabel}
        aria-autocomplete="list"
        aria-expanded={expanded}
        aria-controls={listId}
        aria-activedescendant={expanded && active >= 0 ? optionId(active) : undefined}
        aria-describedby={showUnknown ? `${id}-hint` : undefined}
        value={value}
        onFocus={() => setTouched(true)}
        onChange={(e) => {
          setTouched(true);
          setOpen(true);
          setActive(-1);
          onChange(e.target.value);
        }}
        onKeyDown={onKeyDown}
        onBlur={() => {
          setOpen(false);
          setActive(-1);
        }}
      />
      <ul id={listId} role="listbox" aria-label={t("combobox.listLabel")} className="combobox-list" hidden={!expanded}>
        {options.map((o, i) => (
          <li
            key={o.value}
            id={optionId(i)}
            role="option"
            aria-selected={i === active}
            className={`combobox-option${i === active ? " is-active" : ""}`}
            // Keep focus in the input so blur does not close the list before the click lands.
            onMouseDown={(e) => {
              e.preventDefault();
              choose(o);
            }}
          >
            <span dir="auto">{o.value}</span>
            {(o.codes?.length || o.category) && (
              <span className="muted small combobox-meta">
                {o.codes?.length ? <Ltr>{o.codes.join(", ")}</Ltr> : null}
                {o.codes?.length && o.category ? " · " : null}
                {o.category ? <span dir="auto">{o.category}</span> : null}
              </span>
            )}
          </li>
        ))}
      </ul>
      {showUnknown && (
        <p id={`${id}-hint`} className="hint muted small">
          {t("combobox.hintUnknown")}
        </p>
      )}
    </div>
  );
}
