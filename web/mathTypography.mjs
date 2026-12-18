import vue from "@vitejs/plugin-vue";
import { MagicString, parse } from "vue/compiler-sfc";
import { normalizePath } from "vite";

const literalTags = new Set(["pre", "code", "kbd", "samp", "script", "style", "textarea", "input", "select", "option", "svg", "math"]);
/** Own text through a Vue directive, rather than mutating Vue-managed text nodes. */
export function mathTextTransform() {
  const skipped = new WeakSet();
  return (node, context) => {
    if (skipped.has(context.parent) || (node.type === 1 && (literalTags.has(node.tag)
      || node.props.some((p) => p.type === 6 && (p.name === "contenteditable" || p.name === "data-math-literal"))))) {
      skipped.add(node);
      return;
    }
    // Structural IF/FOR nodes share child arrays with compiler closures. Never
    // replace those arrays: transform only the original template elements.
    if (![0, 1].includes(node.type) || !node.children) return;
    const children = [];
    for (let i = 0; i < node.children.length;) {
      const group = [];
      while (i < node.children.length && [2, 5].includes(node.children[i].type)) group.push(node.children[i++]);
      if (group.length) {
        if (group.some((child) => child.type === 5 || /[_^$\\]/.test(child.content))) {
          const loc = group[0].loc;
          const content = group.map((child) => child.type === 2 ? JSON.stringify(child.content)
            : `courseMathDisplay(${child.content.content})`).join(" + ");
          children.push({ type: 1, tag: "course-text", tagType: 0, ns: 0, isSelfClosing: false, loc,
            props: [{ type: 7, name: "math-text", arg: undefined, modifiers: [], loc,
              exp: { type: 4, content, isStatic: false, constType: 0, loc } }], children: [] });
        } else children.push(...group);
      } else children.push(node.children[i++]);
    }
    node.children = children;
  };
}

export function mathTypographyPlugins() {
  let root;
  return [{
    name: "course-math-typography", enforce: "pre",
    configResolved(config) { root = normalizePath(config.root) + "/"; },
    transform(code, id) {
      if (!id.endsWith(".vue") || !normalizePath(id).startsWith(root)) return;
      const { descriptor } = parse(code);
      const source = new MagicString(code);
      const statement = '\nimport { mathTextDirective as courseMathDirective } from "/src/mathTextDirective";\nimport { toDisplayString as courseDisplayString } from "vue";\nconst vMathText = courseMathDirective;\nconst courseMathDisplay = courseDisplayString;\n';
      if (descriptor.scriptSetup) source.appendLeft(descriptor.scriptSetup.loc.start.offset, statement);
      else source.prepend(`<script setup${descriptor.script?.lang ? ` lang="${descriptor.script.lang}"` : ""}>${statement}</script>\n`);
      return { code: source.toString(), map: source.generateMap({ hires: true, source: id }) };
    },
  }, vue({ template: { compilerOptions: { nodeTransforms: [mathTextTransform()] } } })];
}
