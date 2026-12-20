// Optional add-ons another script can register, such as a bar that switches between test accounts.
// The main bundle only reads this registry; it works the same with nothing registered. An add-on
// sets window.paaludarExtras and fires "paaludar:extras", so it may load before or after the app.

import type { ComponentType } from "react";
import type { Me } from "./types";

export interface BarProps {
  me: Me | null;
  day: string;
  setDay: (day: string) => void;
  signedIn: (me: Me) => void;
}

export interface Extras {
  Bar?: ComponentType<BarProps>;
}

declare global {
  interface Window { paaludarExtras?: Extras }
}

export const EXTRAS_EVENT = "paaludar:extras";
export const readExtras = (): Extras => window.paaludarExtras ?? {};
