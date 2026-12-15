const day = 86400000;
export function periodRows(rows, period) {
  if (!rows.length) return [];
  const byDate = new Map(rows.map(row => [row.date, row]));
  const dates = [...byDate.keys()].sort();
  const calendar = [];
  for (let t = Date.parse(dates[0]); t <= Date.parse(dates.at(-1)); t += day) {
    const date = new Date(t).toISOString().slice(0, 10);
    calendar.push(byDate.get(date) ?? {date});
  }
  const complete = d => d.missing === 0 && d.draws != null;
  if (period === "seven") return calendar.filter(complete).slice(-7);
  if (period === "window") {
    let end = calendar.length;
    while (end && !complete(calendar[end - 1])) end--;
    let start = end;
    while (start && complete(calendar[start - 1])) start--;
    return calendar.slice(start, end);
  }
  return calendar;
}

export function timeline(history, tr, num) {
  const box = document.querySelector("#timeline");
  const period = box.querySelector("#period");
  const measure = box.querySelector("#measure");
  const plot = box.querySelector(".bars");
  const reading = box.querySelector("output");
  const paint = () => {
    const rows = periodRows(period.value === "all" ? [history.preAnnouncement, ...history.operations] : history.operations, period.value);
    const key = measure.value;
    const label = measure.selectedOptions[0].textContent;
    const value = row => row[key] == null ? null : Number(row[key]) / (key === "gasWei" ? 1e18 : 1);
    const max = Math.max(1e-12, ...rows.map(r => (value(r) ?? 0) + (key === "draws" ? r.missing || 0 : 0)));
    const unknown = tr("待确认", "Unknown");
    plot.replaceChildren();
    reading.textContent = tr("还没有记录完整的日期", "No complete days yet");
    rows.forEach(row => {
      const v = value(row);
      const button = document.createElement("button");
      const info = row.date + " UTC · " + label + " " + (v == null ? unknown : num(v, key === "gasWei" ? 8 : 0))
        + " · " + tr("待确认编号 ", "Unconfirmed IDs: ") + num(row.missing);
      button.setAttribute("aria-label", info);
      const show = () => {
        reading.textContent = info;
        plot.querySelector("[aria-current]")?.removeAttribute("aria-current");
        button.setAttribute("aria-current", "true");
      };
      for (const event of ["pointerenter", "focus", "click"]) button.addEventListener(event, show);
      const column = document.createElement("span");
      if (row.missing) {
        const gap = document.createElement("i");
        gap.style.height = key === "draws" ? Math.max(2, 100 * row.missing / max) + "%" : "4px";
        column.append(gap);
      }
      if (v == null) column.append("?");
      else {
        const paid = document.createElement("b");
        paid.style.height = 100 * v / max + "%";
        if (v) paid.style.minHeight = "2px";
        column.append(paid);
      }
      button.append(column, row.date.slice(5).replace("-", "/"));
      plot.append(button);
      show();
    });
    plot.scrollLeft = period.value === "all" ? 0 : plot.scrollWidth;
  };
  period.onchange = measure.onchange = paint;
  paint();
}
