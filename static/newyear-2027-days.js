export const FIRST_DAY = 20270101;
export const LAST_DAY = 20270220;
const PHRASES = [
  [20270101, "新年快樂"],
  [20270111, "洗耳恭聽"],
  [20270123, "食尾牙", "nan-Hant"],
  [20270124, "洗耳恭聽"],
  [20270131, "廿四送神", "nan-Hant"],
  [20270201, "欲過年矣", "nan-Hant"],
  [20270205, "二九暝圍爐", "nan-Hant"],
  [20270206, "初一早", "nan-Hant"],
  [20270207, "初二早", "nan-Hant"],
  [20270208, "初三睏甲飽", "nan-Hant"],
  [20270209, "初四接神", "nan-Hant"],
  [20270210, "初五隔開", "nan-Hant"],
  [20270211, "開工大吉"],
  [20270212, "初七七元", "nan-Hant"],
  [20270213, "初八完全", "nan-Hant"],
  [20270214, "初九天公生", "nan-Hant"],
  [20270215, "初十有食食", "nan-Hant"],
  [20270216, "十一請囝婿", "nan-Hant"],
  [20270217, "十二查某囝轉來拜", "nan-Hant"],
  [20270218, "十三食泔糜仔配芥菜", "nan-Hant"],
  [20270219, "十四結燈棚", "nan-Hant"],
  [20270220, "十五上元暝", "nan-Hant"],
];
const MORE = [
  ["新年快樂"],
  ["年年有魚"],
  ["有聽有保庇", "nan-Hant"],
  ["洗耳恭聽"],
  ["三羊開泰"],
];

export function dayOf(date) {
  return date.getFullYear() * 10000 + (date.getMonth() + 1) * 100 + date.getDate();
}

export function inSeason(day) {
  return day >= FIRST_DAY && day <= LAST_DAY;
}

export function msUntilTomorrow(date) {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate() + 1).getTime() - date.getTime();
}

export function phrasesOn(day) {
  const [, text, lang] = PHRASES.findLast(([from]) => from <= day);
  return [[text, lang], ...MORE.filter(([other]) => other !== text)].map(([words, spoken = "zh-Hant-TW"]) => ({
    text: words,
    lang: spoken,
  }));
}
