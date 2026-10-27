import { SERVICES, type Product } from "../products";
import { Icon } from "./Icon";

/** A service's icon tile (gold for Denial Recovery, the flagship); the name next to it carries the meaning. */
export function ServiceGlyph({ id, size = "md" }: { id: Product; size?: "md" | "lg" | "xl" }) {
  const gold = id === "recovery";
  const px = size === "xl" ? 28 : size === "lg" ? 24 : 20;
  return (
    <span className={`svc-glyph${gold ? " is-gold" : ""}${size !== "md" ? ` is-${size}` : ""}`} aria-hidden="true">
      <Icon name={SERVICES[id].icon} size={px} />
    </span>
  );
}
