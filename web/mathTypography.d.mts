import type { PluginOption } from "vite";
export function mathTypographyPlugins(): PluginOption[];
export function mathTextTransform(): (node: any, context: any) => void;
export function injectHtmlMath(html: string, script: string): string;
export function correctFinalHtmlProvenance(html: string, filename: string): string;
