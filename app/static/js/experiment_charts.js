
/**
 * FileEco Analytics
 * Визуализация результатов файловых экспериментов.
 *
 * Построение интерактивных SVG-графиков
 * без сторонних библиотек.
 */

(() => {

    "use strict";

    const SVG_NS = "http://www.w3.org/2000/svg";

    const formatter = new Intl.NumberFormat("ru-RU", {
        maximumFractionDigits: 6
    });

    const colors = {
        primary: "#10b981",
        secondary: "#3b82f6",
        warning: "#f59e0b",
        danger: "#ef4444",
        purple: "#8b5cf6"
    };


    // ==================================================
    // Вспомогательные функции
    // ==================================================

    function format(value, digits = 6) {

        if (!isNumber(value)) {
            return "—";
        }

        return value.toLocaleString("ru-RU", {
            maximumFractionDigits: digits
        });

    }


    function isNumber(value) {

        return typeof value === "number"
            && Number.isFinite(value);

    }


    function svgElement(tag, attributes = {}, text = null) {

        const element = document.createElementNS(
            SVG_NS,
            tag
        );

        Object.entries(attributes).forEach(
            ([key, value]) => {

                element.setAttribute(
                    key,
                    String(value)
                );

            }
        );

        if (text !== null) {

            element.textContent = text;

        }

        return element;

    }


    function getThemeColors() {

        const styles = getComputedStyle(
            document.documentElement
        );

        function read(name, fallback) {

            return styles
                .getPropertyValue(name)
                .trim() || fallback;

        }

        return {
            text: read("--text", "#e2e8f0"),

            muted: read("--text-secondary", "#94a3b8"),

            grid: read("--border", "#334155"),

            surface: read("--surface", "#141c26"),

            primary: read("--accent", colors.primary),

            danger: read("--danger", colors.danger),

            success: read("--success", colors.primary)
        };

    }


    function showEmpty(container, message) {

        container.replaceChildren();

        const element = document.createElement("div");

        element.className = "experiment-chart-empty";

        element.textContent = message;

        container.appendChild(element);

    }


    // ==================================================
    // SVG-контейнер
    // ==================================================

    function createChart(
        container,
        title,
        width = 760,
        height = 340
    ) {

        container.replaceChildren();

        const theme = getThemeColors();

        const svg = svgElement("svg", {

            xmlns: SVG_NS,

            viewBox: `0 0 ${width} ${height}`,

            width,

            height,

            role: "img",

            "aria-label": title,

            "font-family": "Arial, sans-serif",

            class: "experiment-svg-chart"

        });

        svg.appendChild(
            svgElement("title", {}, title)
        );

        svg.appendChild(
            svgElement("rect", {

                x: 0,

                y: 0,

                width,

                height,

                rx: 12,

                fill: theme.surface

            })
        );

        container.appendChild(svg);

        return svg;

    }


    // ==================================================
    // Интерактивные подсказки
    // ==================================================

    function createTooltip(container) {

        const tooltip = document.createElement("div");

        tooltip.className = "experiment-chart-tooltip";

        tooltip.hidden = true;

        container.appendChild(tooltip);

        return tooltip;

    }


    function bindTooltip(
        element,
        tooltip,
        container,
        message
    ) {

        element.setAttribute("tabindex", "0");

        element.setAttribute("aria-label", message);

        element.appendChild(
            svgElement("title", {}, message)
        );

        function show(event) {

            tooltip.textContent = message;

            tooltip.hidden = false;

            const bounds =
                container.getBoundingClientRect();

            const target =
                element.getBoundingClientRect();

            const x = event.type === "focus"
                ? target.left + target.width / 2
                : event.clientX;

            const y = event.type === "focus"
                ? target.top
                : event.clientY;

            const left = Math.max(
                0,
                Math.min(
                    x - bounds.left + 12,
                    container.clientWidth -
                    tooltip.offsetWidth - 8
                )
            );

            tooltip.style.left = `${left}px`;

            tooltip.style.top = `${
                Math.max(
                    0,
                    y - bounds.top -
                    tooltip.offsetHeight - 12
                )
            }px`;

        }

        function hide() {

            tooltip.hidden = true;

        }

        element.addEventListener("mouseenter", show);

        element.addEventListener("mousemove", show);

        element.addEventListener("mouseleave", hide);

        element.addEventListener("focus", show);

        element.addEventListener("blur", hide);

    }


    // ==================================================
    // Линейные графики
    // ==================================================

    function drawLineChart(
        container,
        rows,
        series,
        options = {}
    ) {

        if (!container) {
            return;
        }

        if (!rows.length) {

            showEmpty(
                container,
                "Недостаточно данных для построения графика."
            );

            return;

        }

        const logarithmic =
            options.scale === "logarithmic";

        const validValue = value =>
            isNumber(value) &&
            (!logarithmic || value > 0);

        const values = rows.flatMap(row =>
            series.map(item => row[item.key])
        ).filter(validValue);

        if (!values.length) {

            showEmpty(
                container,

                logarithmic

                    ? "Нет положительных значений для логарифмической шкалы."

                    : "Нет доступных числовых значений."
            );

            return;

        }

        const width = 760;

        const height = 350;

        const margin = {
            top: 45,
            right: 35,
            bottom: 65,
            left: 100
        };

        const plotWidth =
            width - margin.left - margin.right;

        const plotHeight =
            height - margin.top - margin.bottom;

        const theme = getThemeColors();

        const svg = createChart(
            container,
            options.title || "График",
            width,
            height
        );

        const tooltip = createTooltip(container);


        // Масштабирование оси Y.

        const transform = value =>
            logarithmic
                ? Math.log10(value)
                : value;

        let yMin = logarithmic
            ? Math.floor(
                Math.log10(Math.min(...values))
            )
            : Math.min(0, ...values);

        let yMax = logarithmic
            ? Math.ceil(
                Math.log10(Math.max(...values))
            )
            : Math.max(...values) * 1.12;

        if (yMin === yMax) {

            yMax = logarithmic
                ? yMin + 1
                : yMin + 1;

        }


        // Числовая ось X.
        // Расстояние между точками соответствует
        // реальной разнице количества файлов.

        const fileCounts = rows.map(
            row => row.file_count
        );

        const xMin = Math.min(...fileCounts);

        const xMax = Math.max(...fileCounts);

        const xRange = xMax - xMin || 1;

        function xPosition(value) {

            return margin.left +
                ((value - xMin) / xRange) *
                plotWidth;

        }

        function yPosition(value) {

            return margin.top +
                plotHeight -
                (
                    (transform(value) - yMin) /
                    (yMax - yMin)
                ) * plotHeight;

        }


        // Заголовок внутри SVG.

        svg.appendChild(
            svgElement("text", {

                x: margin.left,

                y: 24,

                fill: theme.text,

                "font-size": 13,

                "font-weight": 600

            }, options.title || "")
        );


        // Горизонтальные линии сетки.

        const tickCount = 5;

        for (let index = 0; index <= tickCount; index++) {

            const ratio = index / tickCount;

            const value =
                yMin + (yMax - yMin) * ratio;

            const displayValue = logarithmic
                ? 10 ** value
                : value;

            const y =
                margin.top +
                plotHeight -
                ratio * plotHeight;

            svg.appendChild(
                svgElement("line", {

                    x1: margin.left,

                    y1: y,

                    x2: width - margin.right,

                    y2: y,

                    stroke: theme.grid,

                    "stroke-dasharray": "4 4"

                })
            );

            svg.appendChild(
                svgElement("text", {

                    x: margin.left - 12,

                    y: y + 4,

                    fill: theme.muted,

                    "font-size": 11,

                    "text-anchor": "end"

                }, format(displayValue))
            );

        }


        // Подписи оси X.
        // Пропускаем слишком близкие подписи,
        // чтобы избежать наложения текста.

        let previousLabelX = -Infinity;

        const sortedCounts = [...new Set(fileCounts)]
            .sort((a, b) => a - b);

        sortedCounts.forEach((count, index) => {

            const x = xPosition(count);

            const last =
                index === sortedCounts.length - 1;

            if (!last && xMax !== count) {

                if (xPosition(xMax) - x < 60) {
                    return;
                }

            }

            if (
                !last &&
                x - previousLabelX < 65
            ) {

                return;

            }

            svg.appendChild(
                svgElement("text", {

                    x,

                    y: height - margin.bottom + 24,

                    fill: theme.muted,

                    "font-size": 11,

                    "text-anchor": "middle"

                }, format(count, 0))
            );

            previousLabelX = x;

        });


        // Оси координат.

        svg.appendChild(
            svgElement("line", {

                x1: margin.left,

                y1: margin.top,

                x2: margin.left,

                y2: margin.top + plotHeight,

                stroke: theme.grid

            })
        );

        svg.appendChild(
            svgElement("line", {

                x1: margin.left,

                y1: margin.top + plotHeight,

                x2: width - margin.right,

                y2: margin.top + plotHeight,

                stroke: theme.grid

            })
        );


        // Названия осей.

        svg.appendChild(
            svgElement("text", {

                x: margin.left + plotWidth / 2,

                y: height - 12,

                fill: theme.muted,

                "font-size": 12,

                "text-anchor": "middle"

            }, "Количество файлов")
        );

        svg.appendChild(
            svgElement("text", {

                x: 18,

                y: margin.top + plotHeight / 2,

                transform: `rotate(-90 18 ${
                    margin.top + plotHeight / 2
                })`,

                fill: theme.muted,

                "font-size": 12,

                "text-anchor": "middle"

            }, options.unit || "мс")
        );


        // Построение линий и точек.

        series.forEach(item => {

            let path = "";

            let connected = false;

            const points = [];

            rows.forEach(row => {

                const value = row[item.key];

                if (!validValue(value)) {

                    connected = false;

                    return;

                }

                const x = xPosition(row.file_count);

                const y = yPosition(value);

                path += `${connected ? "L" : "M"} ${x} ${y} `;

                connected = true;

                points.push({
                    x,
                    y,
                    value,
                    count: row.file_count
                });

            });

            svg.appendChild(
                svgElement("path", {

                    d: path,

                    fill: "none",

                    stroke: item.color,

                    "stroke-width": 2.5,

                    "stroke-linecap": "round",

                    "stroke-linejoin": "round"

                })
            );

            points.forEach(point => {

                const circle = svgElement("circle", {

                    cx: point.x,

                    cy: point.y,

                    r: 5,

                    fill: item.color,

                    stroke: theme.surface,

                    "stroke-width": 2,

                    class: "experiment-chart-point"

                });

                svg.appendChild(circle);

                bindTooltip(
                    circle,
                    tooltip,
                    container,

                    `${item.label}\n` +
                    `Файлов: ${format(point.count, 0)}\n` +
                    `${format(point.value)} ${options.unit || "мс"}`
                );

            });

        });


        // Легенда внутри SVG для экспорта.

        let legendX = margin.left;

        series.forEach(item => {

            svg.appendChild(
                svgElement("circle", {

                    cx: legendX,

                    cy: height - 36,

                    r: 4,

                    fill: item.color

                })
            );

            svg.appendChild(
                svgElement("text", {

                    x: legendX + 10,

                    y: height - 32,

                    fill: theme.muted,

                    "font-size": 10

                }, item.label)
            );

            legendX += item.label.length * 7 + 35;

        });


        // Уведомление об исключённых нулевых значениях.

        if (
            logarithmic &&
            rows.some(row =>
                series.some(item =>
                    isNumber(row[item.key]) &&
                    row[item.key] <= 0
                )
            )
        ) {

            const note = document.createElement("p");

            note.className = "experiment-chart-note";

            note.textContent =
                "Нулевые значения не отображаются " +
                "на логарифмической шкале.";

            container.appendChild(note);

        }

    }


    // ==================================================
    // Горизонтальные столбчатые графики
    // ==================================================

    function drawBarChart(
        container,
        rows,
        options = {}
    ) {

        if (!container) {
            return;
        }

        const validRows = rows.filter(
            row => isNumber(row.value)
        );

        if (!validRows.length) {

            showEmpty(
                container,
                "Недостаточно данных для сравнения."
            );

            return;

        }

        const width = 760;

        const rowHeight = 48;

        const height =
            validRows.length * rowHeight + 100;

        const margin = {
            top: 45,
            left: 200,
            right: 90,
            bottom: 40
        };

        const plotWidth =
            width - margin.left - margin.right;

        const theme = getThemeColors();

        const svg = createChart(
            container,
            options.title || "Сравнение операций",
            width,
            height
        );

        const tooltip = createTooltip(container);

        const values = validRows.map(
            row => row.value
        );

        let min = Math.min(0, ...values);

        let max = Math.max(0, ...values);

        if (isNumber(options.reference)) {

            min = Math.min(min, options.reference);

            max = Math.max(max, options.reference);

        }

        if (min === max) {
            max = min + 1;
        }

        const range = max - min;

        function xPosition(value) {

            return margin.left +
                ((value - min) / range) *
                plotWidth;

        }

        const zeroX = xPosition(0);


        svg.appendChild(
            svgElement("text", {

                x: 20,

                y: 24,

                fill: theme.text,

                "font-size": 13,

                "font-weight": 600

            }, options.title || "")
        );


        // Нулевая линия.

        svg.appendChild(
            svgElement("line", {

                x1: zeroX,

                y1: margin.top - 10,

                x2: zeroX,

                y2: height - margin.bottom,

                stroke: theme.grid

            })
        );


        validRows.forEach((row, index) => {

            const y =
                margin.top + index * rowHeight;

            const valueX = xPosition(row.value);

            const barX = Math.min(
                zeroX,
                valueX
            );

            const barWidth = Math.abs(
                valueX - zeroX
            );

            const reference =
                options.reference ?? 0;

            const color =
                row.value > reference

                    ? theme.danger

                    : row.value < reference

                        ? theme.success

                        : theme.muted;


            svg.appendChild(
                svgElement("text", {

                    x: margin.left - 12,

                    y: y + 20,

                    fill: theme.text,

                    "font-size": 11,

                    "text-anchor": "end"

                }, row.label)
            );


            const bar = svgElement("rect", {

                x: barX,

                y: y + 3,

                width: barWidth,

                height: 26,

                rx: 5,

                fill: color,

                opacity: 0.85,

                class: "experiment-chart-bar"

            });

            svg.appendChild(bar);


            svg.appendChild(
                svgElement("text", {

                    x: width - 12,

                    y: y + 20,

                    fill: theme.text,

                    "font-size": 12,

                    "font-weight": 600,

                    "text-anchor": "end"

                }, `${format(row.value, 3)}${options.suffix || ""}`)
            );


            bindTooltip(
                bar,
                tooltip,
                container,

                `${row.label}\n` +
                `${format(row.value)}${options.suffix || ""}`
            );

        });


        // Базовый уровень сравнения.

        if (isNumber(options.reference)) {

            const x = xPosition(options.reference);

            svg.appendChild(
                svgElement("line", {

                    x1: x,

                    y1: margin.top - 10,

                    x2: x,

                    y2: height - margin.bottom,

                    stroke: theme.muted,

                    "stroke-width": 1.5,

                    "stroke-dasharray": "5 5"

                })
            );

        }


        svg.appendChild(
            svgElement("text", {

                x: width / 2,

                y: height - 10,

                fill: theme.muted,

                "font-size": 11,

                "text-anchor": "middle"

            }, options.footer || "")
        );

    }


    // ==================================================
    // Автоматические количественные выводы
    // ==================================================

    function renderConclusions(
        container,
        statistics
    ) {

        if (!container) {
            return;
        }

        container.replaceChildren();

        const summary = statistics.summary || {};

        const comparisons =
            statistics.comparisons || [];

        function add(title, message, type = "neutral") {

            const item = document.createElement("div");

            item.className =
                `experiment-conclusion conclusion-${type}`;

            const heading =
                document.createElement("strong");

            heading.textContent = title;

            const paragraph =
                document.createElement("p");

            paragraph.textContent = message;

            item.append(heading, paragraph);

            container.appendChild(item);

        }


        add(

            "Масштаб исследования",

            `Проведено ${format(statistics.measurements_count, 0)} ` +
            `измерений. Количество файлов изменялось ` +
            `от ${format(summary.min_file_count, 0)} ` +
            `до ${format(summary.max_file_count, 0)}. ` +
            `Рост количества объектов составил ` +
            `${format(summary.file_count_factor, 2)} раза.`

        );


        const finalComparisons = comparisons.filter(
            row =>
                row.file_count === summary.max_file_count &&
                isNumber(row.slowdown_factor)
        );

        const slowed = finalComparisons
            .filter(row => row.slowdown_factor > 1)
            .sort(
                (a, b) =>
                    b.slowdown_factor -
                    a.slowdown_factor
            );

        const accelerated = finalComparisons
            .filter(row => row.slowdown_factor < 1)
            .sort(
                (a, b) =>
                    a.slowdown_factor -
                    b.slowdown_factor
            );


        if (slowed.length) {

            const item = slowed[0];

            add(

                "Наибольшее наблюдаемое замедление",

                `Операция «${item.operation_title}»: ` +
                `среднее время изменилось с ` +
                `${format(item.baseline_mean_time_ms)} мс ` +
                `до ${format(item.mean_time_ms)} мс. ` +
                `Коэффициент замедления составил ` +
                `${format(item.slowdown_factor, 3)}×, ` +
                `изменение времени — ` +
                `${format(item.time_change_percent, 2)}%.`,

                "warning"

            );

        } else if (finalComparisons.length) {

            add(

                "Наблюдаемое замедление",

                "При сравнении минимального и максимального " +
                "наборов увеличения среднего времени " +
                "среди сопоставимых операций не обнаружено."

            );

        } else {

            add(

                "Ограничение сравнения",

                "Недостаточно сопоставимых значений " +
                "для расчёта коэффициентов замедления."

            );

        }


        if (accelerated.length) {

            const item = accelerated[0];

            add(

                "Наблюдаемое ускорение",

                `Операция «${item.operation_title}» ` +
                `показала уменьшение среднего времени ` +
                `на ${format(
                    Math.abs(item.time_change_percent),
                    2
                )}%. ` +
                `Это наблюдение может зависеть от кэширования ` +
                `и других условий выполнения.`,

                "success"

            );

        }


        add(

            "Сопоставление операций",

            `Среди сопоставимых операций: ` +
            `увеличение среднего времени — ${slowed.length}, ` +
            `уменьшение — ${accelerated.length}, ` +
            `без изменения — ${
                finalComparisons.length -
                slowed.length -
                accelerated.length
            }. ` +
            `Всего сопоставимых операций: ` +
            `${finalComparisons.length}.`

        );


        if (
            isNumber(
                summary.mean_coefficient_of_variation_percent
            )
        ) {

            add(

                "Вариативность измерений",

                `Средний коэффициент вариации составил ` +
                `${format(
                    summary.mean_coefficient_of_variation_percent,
                    2
                )}%, максимальный — ` +
                `${format(
                    summary.max_coefficient_of_variation_percent,
                    2
                )}%. ` +
                `Эти показатели характеризуют разброс ` +
                `результатов повторных измерений.`

            );

        }

    }


    // ==================================================
    // Сохранение SVG
    // ==================================================

    function downloadChart(chartId) {

        const container =
            document.getElementById(chartId);

        const svg = container?.querySelector("svg");

        if (!svg) {
            return;
        }

        const copy = svg.cloneNode(true);

        copy.setAttribute("xmlns", SVG_NS);

        copy.querySelectorAll("[tabindex]").forEach(
            element => element.removeAttribute("tabindex")
        );

        const serializer = new XMLSerializer();

        const source = serializer.serializeToString(copy);

        const blob = new Blob(

            [
                '<?xml version="1.0" encoding="UTF-8"?>\n',
                source
            ],

            {
                type: "image/svg+xml;charset=utf-8"
            }

        );

        const url = URL.createObjectURL(blob);

        const link = document.createElement("a");

        link.href = url;

        link.download = `fileeco-${chartId}.svg`;

        document.body.appendChild(link);

        link.click();

        link.remove();

        window.setTimeout(
            () => URL.revokeObjectURL(url),
            1000
        );

    }


    // ==================================================
    // Инициализация визуализации
    // ==================================================

    function init() {

        const root = document.querySelector(
            "[data-experiment-charts]"
        );

        if (!root) {
            return;
        }

        const dataElement = document.getElementById(
            "experiment-chart-data"
        );

        if (!dataElement) {
            return;
        }

        let statistics;

        try {

            statistics = JSON.parse(
                dataElement.textContent
            );

        } catch (error) {

            console.error(
                "Ошибка чтения статистики эксперимента.",
                error
            );

            return;

        }

        const rows =
            statistics.operation_statistics || [];

        const comparisons =
            statistics.comparisons || [];

        const summary =
            statistics.summary || {};

        const operationSelect =
            document.getElementById("chart-operation");

        const scaleSelect =
            document.getElementById("chart-scale");


        function render() {

            const theme = getThemeColors();

            const operation = operationSelect.value;

            const scale = scaleSelect.value;

            const selectedRows = rows
                .filter(row => row.operation === operation)
                .sort(
                    (a, b) =>
                        a.file_count - b.file_count
                );

            const operationTitle =
                selectedRows[0]?.operation_title ||
                operation;

            const scaleTitle =
                scale === "logarithmic"
                    ? "логарифмическая шкала"
                    : "линейная шкала";


            // Среднее время выполнения.

            drawLineChart(

                document.getElementById("time-chart"),

                selectedRows,

                [
                    {
                        key: "mean_time_ms",

                        label: "Среднее",

                        color: theme.primary
                    }
                ],

                {
                    title:
                        `${operationTitle}: среднее время, ${scaleTitle}`,

                    unit: "мс",

                    scale
                }

            );


            // Разброс измерений.

            drawLineChart(

                document.getElementById("variation-chart"),

                selectedRows,

                [
                    {
                        key: "min_time_ms",

                        label: "Минимум",

                        color: colors.secondary
                    },

                    {
                        key: "mean_time_ms",

                        label: "Среднее",

                        color: theme.primary
                    },

                    {
                        key: "max_time_ms",

                        label: "Максимум",

                        color: colors.warning
                    }
                ],

                {
                    title: `${operationTitle}: разброс, ${scaleTitle}`,

                    unit: "мс",

                    scale
                }

            );


            // Расчётная производительность.

            drawLineChart(

                document.getElementById("performance-chart"),

                selectedRows,

                [
                    {
                        key: "operations_per_second",

                        label: "Операций/с",

                        color: colors.purple
                    }
                ],

                {
                    title: `${operationTitle}: производительность`,

                    unit: "операций/с",

                    scale: "linear"
                }

            );


            // Сравнение крайних размеров наборов.

            const finalComparisons = comparisons.filter(
                row =>
                    row.file_count === summary.max_file_count
            );


            drawBarChart(

                document.getElementById("slowdown-chart"),

                finalComparisons.map(row => ({
                    label: row.operation_title,

                    value: row.slowdown_factor
                })),

                {
                    title: "Коэффициент замедления операций",

                    reference: 1,

                    suffix: "×",

                    footer:
                        "1× — базовый уровень; больше 1× — замедление"
                }

            );


            drawBarChart(

                document.getElementById("change-chart"),

                finalComparisons.map(row => ({
                    label: row.operation_title,

                    value: row.time_change_percent
                })),

                {
                    title: "Изменение среднего времени",

                    reference: 0,

                    suffix: "%",

                    footer:
                        "Положительное значение — увеличение времени"
                }

            );


            // Отключение экспорта пустых графиков.

            root.querySelectorAll(
                "[data-download-chart]"
            ).forEach(button => {

                const container = document.getElementById(
                    button.dataset.downloadChart
                );

                button.disabled =
                    !container?.querySelector("svg");

            });

        }


        operationSelect.addEventListener(
            "change",
            render
        );

        scaleSelect.addEventListener(
            "change",
            render
        );


        // Экспорт графиков.

        root.querySelectorAll(
            "[data-download-chart]"
        ).forEach(button => {

            button.addEventListener("click", () => {

                downloadChart(
                    button.dataset.downloadChart
                );

            });

        });


        // Обновление цветов при переключении темы.

        const themeObserver = new MutationObserver(
            render
        );

        themeObserver.observe(
            document.documentElement,

            {
                attributes: true,

                attributeFilter: ["data-theme"]
            }
        );


        renderConclusions(

            document.getElementById(
                "experiment-conclusions"
            ),

            statistics

        );

        render();

    }


    if (document.readyState === "loading") {

        document.addEventListener(
            "DOMContentLoaded",
            init,
            { once: true }
        );

    } else {

        init();

    }

})();
