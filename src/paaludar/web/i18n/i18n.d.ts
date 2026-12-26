export const LANGUAGES: [string, string][];
export const lang: string;
export const active: boolean;
export const INLINE: Set<string>;
export function choose(code: string): void;
export function add(words: Record<string, string>): void;
export function tr(text: string): string | null;
export function hold(i: number): string;
export function release(s: string): (string | number)[];
