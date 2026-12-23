import { createContext, useContext } from "react";
import type { Extras } from "./extras";
import type { Federation, GroupRow, Me, OrderSummary, Trade } from "./types";

export type Page = "home" | "new-order" | "groups" | "accounts" | "requests" | "federations";

export interface AppCtx {
  me: Me;
  readOnly: boolean; // viewers and the platform admin see everything and change nothing
  orders: OrderSummary[];
  groups: GroupRow[];
  feds: Federation[];
  trades: Trade[];
  day: string;
  go: (page: Page) => void;
  /** Fetch orders and groups again (after a new order or group), then the view. */
  refresh: () => Promise<void>;
  showOrder: (id: number) => void;
  extras: Extras;
}

export const AppContext = createContext<AppCtx | null>(null);
export const useApp = () => {
  const c = useContext(AppContext);
  if (!c) throw new Error("useApp outside AppContext");
  return c;
};
