import { describe, expect, it } from "vitest";
import type { HourIndicators } from "../replay/indicators";
import type { LineWait } from "../statistics/data";
import {
  answerText,
  busesText,
  changeText,
  cityChange,
  cityText,
  corridorHours,
  corridorText,
  earthLaps,
  minutesText,
  slowestHour,
} from "../statistics/text";
import { evenLeft, linePath } from "../statistics/wait-chart";

/** What is left at 0, 1, 2... minutes, in minutes. */
function line(...left: (number | null)[]): LineWait {
  const remaining_secs = left.map((value) => (value === null ? null : 60 * value));
  return { id: "3459-10", buses: 40, even_secs: 300, remaining_secs };
}

function hour(hour: number, city: number | null, inside: number | null, outside: number | null) {
  return {
    hour,
    speed_kmh: city,
    corridor_speed_kmh: inside,
    outside_corridor_speed_kmh: outside,
    average_wait_secs: null,
    scheduled_wait_secs: null,
  } satisfies HourIndicators;
}

describe("the answer", () => {
  it("tells what is left, in the singular too", () => {
    expect(answerText(line(9, 8, 1), 1)).toBe(
      "Depois de 1 minuto esperando a 3459-10, ainda faltam, em média, 8 minutos.",
    );
    expect(answerText(line(9, 8, 1), 2)).toContain("ainda falta, em média, 1 minuto.");
    expect(answerText(line(9), 0)).toBe(
      "Quem chega agora no ponto da 3459-10 espera, em média, 9 minutos.",
    );
  });

  it("does not make up a number when few buses took that long", () => {
    expect(answerText(line(9, null), 1)).toContain("não dá pra fazer essa conta");
    expect(changeText(line(9, null), 1)).toBe("");
  });

  it("compares the rounded minutes, the ones on the screen", () => {
    expect(changeText(line(9.4, 8.6), 1)).toContain("continua na mesma");
    expect(changeText(line(9, 7), 1)).toContain("Esperar 1 minuto tirou 2 minutos");
    expect(changeText(line(9, 12), 1)).toContain("ficou pior");
  });

  it("never says zero minutes", () => {
    expect(minutesText(20)).toBe("menos de 1 minuto");
  });
});

describe("the city", () => {
  it("counts only the lines with a value, and takes the one in the middle", () => {
    const lines = [line(10, 9), line(10, 6), line(10, 12), line(10, null)];
    expect(cityChange(lines, 1)).toEqual({ lines: 3, shorter: 2, medianGain: 60 });
    expect(cityChange([line(10, null)], 1)).toBeNull();
    expect(cityText(cityChange(lines, 1), 1)).toContain("Em 2 das 3 linhas");
    expect(cityText(cityChange([line(10, 9)], 1), 1)).toContain("Em todas as 1 linhas");
  });

  it("leaves the hours without data out", () => {
    const hours = [hour(0, null, null, null), hour(1, 20, 25, 18), hour(2, 12, 11, 13)];
    expect(corridorHours(hours)).toEqual({ faster: 1, hours: 2 });
    expect(corridorText({ faster: 1, hours: 2 })).toContain("Em 1 das 2 horas medidas");
    expect(corridorText({ faster: 2, hours: 2 })).toContain("Em todas as 2 horas medidas");
    expect(slowestHour(hours)?.hour).toBe(2);
    expect(slowestHour([])).toBeNull();
  });

  it("rounds the buses as the map does", () => {
    expect(busesText({ time: "08:27", buses: 10_278 })).toBe(
      "cerca de 10.300 ônibus ao mesmo tempo, às 8h27",
    );
  });

  it("gives only whole laps", () => {
    expect(earthLaps(161_533)).toBe("4");
  });
});

describe("the chart", () => {
  it("breaks the line where there is no value", () => {
    expect(linePath([10, null, 5], 10)).toBe("M0.00 0.00M100.00 50.00");
  });

  it("takes half a minute for each one waited with even buses, down to zero", () => {
    expect(evenLeft(line(9), 4)).toBe(3);
    expect(evenLeft(line(9), 20)).toBe(0);
  });
});
