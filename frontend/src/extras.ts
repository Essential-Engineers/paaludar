// Optional add-ons another script can register: the demo bar, one-click test accounts under the
// sign-in form, and a call player in a member's panel. The main bundle only reads this registry
// and works the same with nothing registered. An add-on sets window.paaludarExtras and fires
// "paaludar:extras", so it may load before or after the app.

import type { ComponentType } from "react";
import type { LeaderMember, Me } from "./types";

export interface BarProps {
  me: Me | null;
  day: string;
  setDay: (day: string) => void;
  signedIn: (me: Me) => void;
}

export interface CallButtonsProps {
  member: LeaderMember;
  orderId: number;
  day: string;
  ringReal: boolean;
  reload: () => void;
}

export interface Extras {
  Bar?: ComponentType<BarProps>;
  SignInExtra?: ComponentType<{ signedIn: (me: Me) => void }>;
  CallButtons?: ComponentType<CallButtonsProps>;
  sampleOrder?: (day: string) => string; // a purchase order to try, offered beside the paste box
}

declare global {
  interface Window { paaludarExtras?: Extras }
}

export const EXTRAS_EVENT = "paaludar:extras";
export const readExtras = (): Extras => window.paaludarExtras ?? {};
