// Compare terms locally. Keep the displayed course titles and source IDs intact.
function fold(value: string) {
  return value.normalize("NFKC").toLowerCase().replace(/i\s*\/\s*o/g, "io").replace(/\s+/g, "");
}
export function matchesCourse(query: string, fields: (string | undefined | null)[]) {
  const searchable = fields.map(value => fold(value ?? "")).join("\n");
  const words = query.normalize("NFKC").trim().toLowerCase().replace(/i\s*\/\s*o/g,"io").split(/\s+/);
  return words.every(word => searchable.includes(word));
}
export function findSections<T extends {chapter:string; topics:string[]}>(items:T[],query:string) {
  if (!query.trim()) return [];
  const direct:T[] = [], chapter:T[] = [];
  for (const item of items) {
    if (matchesCourse(query,item.topics)) direct.push(item);
    else if (matchesCourse(query,[item.chapter,...item.topics])) chapter.push(item);
  }
  return [...direct,...chapter];
}
export function suggestedTopics(fields: (string | undefined | null)[]) {
  return ["进程", "调度", "分页", "死锁", "文件", "I/O", "磁盘", "中断"]
    .filter(term => matchesCourse(term, fields)).slice(0,5);
}
