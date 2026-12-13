// Show the user's local time consistently in the history and review screens.
export function displayCourseTime(value:string):string {
  const date=new Date(value);
  if (!Number.isFinite(date.getTime())) return value;
  const two=(n:number)=>String(n).padStart(2,"0");
  return `${date.getFullYear()}年${date.getMonth()+1}月${date.getDate()}日 ${two(date.getHours())}:${two(date.getMinutes())}`;
}
