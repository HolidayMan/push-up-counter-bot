// Drive the actual Mini App against the test HTTP server and its seeded database.
document.addEventListener("DOMContentLoaded", async () => {
  async function waitFor(read, description) {
    for (let i = 0; i < 300; i++) {
      if (read()) return;
      await new Promise(resolve => setTimeout(resolve, 50));
    }
    throw Error(description);
  }
  const click = selector => document.querySelector(selector).click();
  const row = id => document.querySelector(`[data-member="${id}"] .member-goal`)?.textContent || "";
  const expect = (id, ...pieces) =>
    waitFor(() => pieces.every(piece => row(id).includes(piece)), pieces.join(" / "));
  try {
    await waitFor(() => document.querySelector("[data-tab=group]"), "group tab");
    click("[data-tab=group]");
    await expect(1, "Сегодня", "0/120", "В процессе");
    click('[data-move="-1"]');
    await expect(1, "10 дек", "107/100", "Цель выполнена");
    await expect(2, "10 дек", "100/110", "Цель не выполнена");
    click("[data-exercise=squat]");
    await expect(1, "10 дек", "8/30", "Цель не выполнена");
    click("[data-exercise=all]");
    await expect(1, "115 повт.", "к цели 108/130");
    click("[data-exercise=pushup]");
    await expect(2, "100/110");
    click('[data-move="-1"]');
    await expect(1, "9 дек", "12 повт.", "Без записанной цели");
    await expect(2, "9 дек", "7 повт.", "День отдыха");
    click('[data-move="-1"]');
    await expect(2, "8 дек", "3/100");
    click("[data-exercise=all]");
    await expect(2, "203 повт.", "к цели 3/100", "Засчитана тренировка");
    click("[data-exercise=pushup]");
    await expect(2, "3/100");
    click('[data-move="1"]');
    await expect(2, "9 дек", "День отдыха");
    click('[data-move="1"]');
    await expect(1, "10 дек", "107/100");
    click('[data-move="1"]');
    await expect(1, "Сегодня", "0/120", "В процессе");
    document.body.dataset.result = "passed";
  } catch (err) {
    document.body.dataset.result = err.message;
  }
});
