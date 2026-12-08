(() => {
    "use strict";

    const dataElement = document.getElementById(
        "dext-performance-data"
    );

    const chart = document.getElementById("dext-chart");

    const operationSelect = document.getElementById(
        "dext-operation"
    );

    const measureSelect = document.getElementById(
        "dext-measure"
    );

    const summary = document.getElementById(
        "dext-chart-summary"
    );

    const table = document.getElementById("dext-results");

    if (
        !dataElement ||
        !chart ||
        !operationSelect ||
        !measureSelect ||
        !summary ||
        !table
    ) {
        return;
    }

    let series;

    try {
        series = JSON.parse(dataElement.textContent);
    } catch (error) {
        console.error("Ошибка загрузки графика.", error);

        summary.textContent =
            "Не удалось загрузить результаты исследования.";

        return;
    }

    if (!Array.isArray(series)) {
        return;
    }

    const NS = "http://www.w3.org/2000/svg";

    const width = 760;
    const height = 320;

    const padding = {
        left: 76,
        right: 32,
        top: 28,
        bottom: 64,
    };

    const plotWidth =
        width - padding.left - padding.right;

    const plotHeight =
        height - padding.top - padding.bottom;

    const numberFormat = new Intl.NumberFormat(
        "ru-RU",
        {
            maximumFractionDigits: 6,
        }
    );

    const integerFormat = new Intl.NumberFormat(
        "ru-RU",
        {
            maximumFractionDigits: 0,
        }
    );

    function formatNumber(value) {
        return numberFormat.format(value);
    }

    function svgElement(tag, attributes = {}, text = "") {

        const element = document.createElementNS(
            NS,
            tag
        );

        Object.entries(attributes).forEach(
            ([name, value]) => {
                element.setAttribute(name, String(value));
            }
        );

        if (text !== "") {
            element.textContent = text;
        }

        return element;
    }

    function append(tag, attributes, text = "") {

        const element = svgElement(
            tag,
            attributes,
            text
        );

        chart.appendChild(element);

        return element;
    }

    function niceMaximum(value) {

        if (!Number.isFinite(value) || value <= 0) {
            return 1;
        }

        const magnitude = Math.pow(
            10,
            Math.floor(Math.log10(value))
        );

        const normalized = value / magnitude;

        const step = [1, 2, 2.5, 5, 10].find(
            item => item >= normalized
        );

        return (step || 10) * magnitude;
    }

    function renderTable(points) {

        table.replaceChildren();

        points.forEach(point => {

            const row = document.createElement("tr");

            const values = [
                integerFormat.format(point.file_count),
                formatNumber(point.mean),
                formatNumber(point.median),
            ];

            values.forEach(value => {

                const cell = document.createElement("td");

                cell.textContent = value;

                row.appendChild(cell);
            });

            table.appendChild(row);
        });
    }

    function render() {

        const operation = series.find(
            item =>
                item.operation === operationSelect.value
        );

        const measure = (
            measureSelect.value === "median"
                ? "median"
                : "mean"
        );

        chart.replaceChildren();

        table.replaceChildren();

        if (!operation || !operation.points.length) {

            summary.textContent =
                "Недостаточно данных для построения графика.";

            return;
        }

        const points = operation.points;

        const values = points.map(
            point => point[measure]
        );

        const maximum = niceMaximum(
            Math.max(...values)
        );

        const minimumCount = points[0].file_count;

        const maximumCount =
            points[points.length - 1].file_count;

        const logMinimum = Math.log10(minimumCount);

        const logMaximum = Math.log10(maximumCount);

        const logRange = logMaximum - logMinimum;

        const x = count => {

            if (logRange === 0) {
                return padding.left + plotWidth / 2;
            }

            return padding.left + (
                (Math.log10(count) - logMinimum) /
                logRange
            ) * plotWidth;
        };

        const y = value => {

            return padding.top + plotHeight -
                value / maximum * plotHeight;
        };

        for (let index = 0; index <= 5; index++) {

            const value = maximum * index / 5;

            const position = y(value);

            append("line", {
                x1: padding.left,
                y1: position,
                x2: width - padding.right,
                y2: position,
                class: "dext-chart-grid",
            });

            append("text", {
                x: padding.left - 12,
                y: position + 4,
                "text-anchor": "end",
                class: "dext-chart-label",
            }, formatNumber(value));
        }

        append("line", {
            x1: padding.left,
            y1: padding.top,
            x2: padding.left,
            y2: padding.top + plotHeight,
            class: "dext-chart-axis",
        });

        append("line", {
            x1: padding.left,
            y1: padding.top + plotHeight,
            x2: width - padding.right,
            y2: padding.top + plotHeight,
            class: "dext-chart-axis",
        });

        append("text", {
            x: padding.left,
            y: 15,
            class: "dext-chart-label",
        }, "Время, мс");

        append("text", {
            x: padding.left + plotWidth / 2,
            y: height - 12,
            "text-anchor": "middle",
            class: "dext-chart-label",
        }, "Количество файлов (логарифмическая шкала)");

        let previousLabel = -Infinity;

        points.forEach((point, index) => {

            const position = x(point.file_count);

            if (
                index !== 0 &&
                index !== points.length - 1 &&
                position - previousLabel < 48
            ) {
                return;
            }

            if (
                index !== points.length - 1 &&
                x(maximumCount) - position < 48
            ) {
                return;
            }

            append("text", {
                x: position,
                y: padding.top + plotHeight + 24,
                "text-anchor": "middle",
                class: "dext-chart-label",
            }, integerFormat.format(point.file_count));

            previousLabel = position;
        });

        const coordinates = points.map(
            point => (
                `${x(point.file_count)},${y(point[measure])}`
            )
        ).join(" ");

        append("polyline", {
            points: coordinates,
            class: "dext-chart-line",
        });

        points.forEach(point => {

            const label = (
                `${integerFormat.format(point.file_count)} ` +
                `файлов: ${formatNumber(point[measure])} мс`
            );

            const circle = append("circle", {
                cx: x(point.file_count),
                cy: y(point[measure]),
                r: 4,
                tabindex: 0,
                "aria-label": label,
                class: "dext-chart-point",
            });

            circle.appendChild(
                svgElement("title", {}, label)
            );
        });

        const first = points[0][measure];

        const last = points[points.length - 1][measure];

        const measureTitle = (
            measure === "mean"
                ? "Среднее время"
                : "Медианное время"
        );

        let message = (
            `${measureTitle}: ` +
            `${formatNumber(first)} мс → ` +
            `${formatNumber(last)} мс.`
        );

        if (points.length > 1 && first > 0) {

            const factor = last / first;

            message += (
                ` Отношение конечного значения ` +
                `к начальному: ${formatNumber(factor)}×.`
            );
        }

        summary.textContent = message;

        chart.setAttribute(
            "aria-label",
            `${operation.title}. ${message}`
        );

        renderTable(points);
    }

    operationSelect.addEventListener("change", render);

    measureSelect.addEventListener("change", render);

    render();

})();