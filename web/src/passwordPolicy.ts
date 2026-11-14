export function passwordValidationMessage(value: string): string | null {
  const length = Array.from(value).length;
  if (length < 8) return "密码长度至少 8 位";
  if (length > 512) return "密码长度不能超过 512 位";
  const missing: string[] = [];
  if (!/[A-Z]/.test(value)) missing.push("大写字母");
  if (!/[a-z]/.test(value)) missing.push("小写字母");
  if (!/[0-9]/.test(value)) missing.push("数字");
  if (!/[^A-Za-z0-9]/.test(value)) missing.push("特殊字符");
  return missing.length ? `密码必须包含${missing.join("、")}` : null;
}
