
/**
 * FileEco Analytics
 * Интерактивность исследовательского модуля.
 */

(() => {

    "use strict";


    // ==================================================
    // Форматирование значений
    // ==================================================

    const numberFormatter = new Intl.NumberFormat("ru-RU");

    const decimalFormatter = new Intl.NumberFormat("ru-RU", {
        maximumFractionDigits: 2
    });

    const operationLabels = {
        create: "Создание",
        read: "Чтение",
        write: "Запись",
        search: "Поиск",
        metadata: "Получение метаданных",
        list: "Перечисление объектов",
        delete: "Удаление"
    };

    const stageLabels = {
        preparing: "Подготовка экспериментальной среды",
        generating: "Генерация тестовых файлов",
        measuring: "Измерение производительности",
        processing: "Статистическая обработка результатов",
        saving: "Сохранение результатов",
        cleaning: "Очистка экспериментальной среды"
    };


    function formatNumber(value) {

        return numberFormatter.format(value);

    }


    function formatBytes(bytes) {

        if (!Number.isFinite(bytes) || bytes < 0) {

            return "—";

        }

        const units = ["Б", "КиБ", "МиБ", "ГиБ", "ТиБ"];

        let value = bytes;

        let index = 0;

        while (
            value >= 1024 &&
            index < units.length - 1
        ) {

            value /= 1024;

            index += 1;

        }

        return `${decimalFormatter.format(value)} ${units[index]}`;

    }


    function setText(id, value) {

        const element = document.getElementById(id);

        if (element) {

            element.textContent = value;

        }

    }


    // ==================================================
    // Настройка эксперимента
    // ==================================================

    function initExperimentForm() {

        const form = document.querySelector(
            "[data-experiment-form]"
        );

        if (!form) {

            return;

        }

        const countsInput = form.querySelector(
            '[name="file_counts"]'
        );

        const sizeInput = form.querySelector(
            '[name="file_size_kib"]'
        );

        const repetitionsInput = form.querySelector(
            '[name="repetitions"]'
        );

        const operations = Array.from(
            form.querySelectorAll(
                'input[name="operations"]'
            )
        );

        const preview = document.getElementById(
            "experiment-count-preview"
        );

        const validation = document.getElementById(
            "experiment-validation"
        );

        const submitButton = document.getElementById(
            "experiment-run-button"
        );

        const limits = {
            minCount: Number(form.dataset.minCount),
            maxCount: Number(form.dataset.maxCount),
            maxDatasets: Number(form.dataset.maxDatasets),
            minSize: Number(form.dataset.minSize),
            maxSize: Number(form.dataset.maxSize),
            minRepetitions: Number(form.dataset.minRepetitions),
            maxRepetitions: Number(form.dataset.maxRepetitions),
            maxMeasurements: Number(form.dataset.maxMeasurements),
            maxDatasetBytes: Number(form.dataset.maxDatasetBytes)
        };

        const available = form.dataset.available === "true";

        let submitting = false;


        function parseCounts() {

            const raw = countsInput.value.trim();

            if (!raw) {

                return null;

            }

            const parts = raw.split(/[,;\s]+/);

            if (
                parts.some(
                    part => !/^[0-9]+$/.test(part)
                )
            ) {

                return null;

            }

            const values = parts.map(Number);

            if (
                values.some(
                    value => !Number.isSafeInteger(value)
                )
            ) {

                return null;

            }

            return values.sort(
                (a, b) => a - b
            );

        }


        function renderCountChips(counts) {

            if (!preview) {

                return;

            }

            preview.replaceChildren();

            if (!counts) {

                return;

            }

            counts.slice(
                0,
                limits.maxDatasets
            ).forEach(count => {

                const chip = document.createElement(
                    "span"
                );

                chip.className = "experiment-count-chip";

                chip.textContent = formatNumber(count);

                preview.appendChild(chip);

            });

        }


        function calculatePreview() {

            const counts = parseCounts();

            const size = Number(sizeInput.value) * 1024;

            const repetitions = Number(
                repetitionsInput.value
            );

            const selectedOperations = operations.filter(
                operation => operation.checked
            ).length;

            const errors = [];

            renderCountChips(counts);


            // Проверка количества файлов.

            if (!counts || counts.length < 2) {

                errors.push(
                    "Укажите минимум два размера набора."
                );

            } else {

                if (counts.length > limits.maxDatasets) {

                    errors.push(
                        `Допускается не более ${limits.maxDatasets} наборов.`
                    );

                }

                if (new Set(counts).size !== counts.length) {

                    errors.push(
                        "Размеры наборов не должны повторяться."
                    );

                }

                if (
                    counts.some(
                        count =>
                            count < limits.minCount ||
                            count > limits.maxCount
                    )
                ) {

                    errors.push(
                        `Количество файлов: от ${limits.minCount} до ${limits.maxCount}.`
                    );

                }

            }


            // Проверка размера файла.

            if (
                !Number.isSafeInteger(size) ||
                !Number.isInteger(Number(sizeInput.value)) ||
                size < limits.minSize ||
                size > limits.maxSize
            ) {

                errors.push(
                    `Размер файла: от ${limits.minSize / 1024} до ${limits.maxSize / 1024} КиБ.`
                );

            }


            // Проверка повторений.

            if (
                !Number.isInteger(repetitions) ||
                repetitions < limits.minRepetitions ||
                repetitions > limits.maxRepetitions
            ) {

                errors.push(
                    `Количество повторений: от ${limits.minRepetitions} до ${limits.maxRepetitions}.`
                );

            }


            // Проверка операций.

            if (selectedOperations === 0) {

                errors.push(
                    "Выберите хотя бы одну файловую операцию."
                );

            }


            const datasetCount = counts
                ? counts.length
                : 0;

            const totalFiles = counts
                ? counts.reduce(
                    (sum, count) => sum + count,
                    0
                )
                : 0;

            const maxFiles = counts && counts.length
                ? counts[counts.length - 1]
                : 0;

            const measurements =
                datasetCount *
                selectedOperations *
                repetitions;

            const maxDatasetSize = maxFiles * size;

            const totalDatasetSize = totalFiles * size;


            if (measurements > limits.maxMeasurements) {

                errors.push(
                    `Максимум ${limits.maxMeasurements} измерений за эксперимент.`
                );

            }

            if (maxDatasetSize > limits.maxDatasetBytes) {

                errors.push(
                    `Объём одного набора не должен превышать ${formatBytes(limits.maxDatasetBytes)}.`
                );

            }


            // Обновление предварительного расчёта.

            const valid = errors.length === 0;

            setText(
                "preview-datasets",
                counts ? formatNumber(datasetCount) : "—"
            );

            setText(
                "preview-operations",
                formatNumber(selectedOperations)
            );

            setText(
                "preview-measurements",
                valid ? formatNumber(measurements) : "—"
            );

            setText(
                "preview-files",
                valid ? formatNumber(totalFiles) : "—"
            );

            setText(
                "preview-max-size",
                valid ? formatBytes(maxDatasetSize) : "—"
            );

            setText(
                "preview-total-size",
                valid ? formatBytes(totalDatasetSize) : "—"
            );


            if (validation) {

                validation.hidden = valid;

                validation.textContent = errors.join(" ");

            }

            if (submitButton) {

                submitButton.disabled =
                    !valid ||
                    !available ||
                    submitting;

            }

            return valid;

        }


        // Готовые конфигурации.

        form.querySelectorAll(
            "[data-file-counts]"
        ).forEach(button => {

            button.addEventListener("click", () => {

                countsInput.value =
                    button.dataset.fileCounts;

                calculatePreview();

            });

        });


        // Массовый выбор операций.

        form.querySelectorAll(
            "[data-select-operations]"
        ).forEach(button => {

            button.addEventListener("click", () => {

                const checked =
                    button.dataset.selectOperations === "all";

                operations.forEach(operation => {

                    operation.checked = checked;

                });

                calculatePreview();

            });

        });


        form.addEventListener(
            "input",
            calculatePreview
        );

        form.addEventListener(
            "change",
            calculatePreview
        );


        // Защита от повторной отправки формы.

        form.addEventListener("submit", event => {

            if (
                submitting ||
                !available ||
                !calculatePreview()
            ) {

                event.preventDefault();

                return;

            }

            submitting = true;

            submitButton.disabled = true;

            submitButton.textContent =
                "Запуск эксперимента...";

        });


        window.addEventListener("pageshow", () => {

            submitting = false;

            if (submitButton) {

                submitButton.textContent =
                    "Запустить эксперимент";

            }

            calculatePreview();

        });


        calculatePreview();

    }


    // ==================================================
    // Получение прогресса
    // ==================================================

    function initExperimentProgress() {

        const panel = document.querySelector(
            "[data-experiment-progress]"
        );

        if (!panel) {

            return;

        }

        const progressUrl = panel.dataset.progressUrl;

        const progressFill = document.getElementById(
            "experiment-progress-fill"
        );

        const progressTrack = document.getElementById(
            "experiment-progress-track"
        );

        const statusElement = document.getElementById(
            "experiment-status"
        );

        const cancelForm = document.getElementById(
            "experiment-cancel-form"
        );

        const cancelButton = document.getElementById(
            "experiment-cancel-button"
        );

        let stopped = false;

        let timer = null;

        let failures = 0;

        let controller = null;


        function stopPolling() {

            stopped = true;

            window.clearTimeout(timer);

            if (controller) {

                controller.abort();

            }

        }


        function updateProgress(data) {

            const progress = data.progress || {};

            const percent = Math.max(
                0,
                Math.min(
                    100,
                    Number(progress.percent) || 0
                )
            );


            if (progressFill) {

                progressFill.style.width =
                    `${percent}%`;

            }

            if (progressTrack) {

                progressTrack.setAttribute(
                    "aria-valuenow",
                    String(percent)
                );

            }


            setText(
                "experiment-progress-percent",
                `${decimalFormatter.format(percent)}%`
            );

            setText(
                "experiment-progress-count",
                `${formatNumber(progress.completed_measurements || 0)} из ${formatNumber(progress.total_measurements || 0)} измерений`
            );

            setText(
                "experiment-stage",
                progress.stage_title ||
                stageLabels[progress.stage] ||
                "Подготовка исследования"
            );

            setText(
                "progress-file-count",
                progress.file_count == null
                    ? "—"
                    : formatNumber(progress.file_count)
            );

            setText(
                "progress-operation",
                operationLabels[progress.operation] || "—"
            );

            setText(
                "progress-repetition",
                progress.repetition ?? "—"
            );

            setText(
                "progress-generated",
                progress.generated_files == null
                    ? "—"
                    : formatNumber(progress.generated_files)
            );


            if (statusElement) {

                const allowedStatuses = [
                    "pending",
                    "running",
                    "completed",
                    "failed",
                    "cancelled"
                ];

                if (allowedStatuses.includes(data.status)) {

                    statusElement.className =
                        `experiment-status status-${data.status}`;

                }

                statusElement.textContent =
                    data.status_title || data.status;

            }


            if (cancelForm) {

                cancelForm.hidden = !data.can_cancel;

            }

            if (cancelButton) {

                cancelButton.disabled =
                    !data.can_cancel ||
                    data.cancellation_requested;

            }


            if (data.cancellation_requested) {

                setText(
                    "experiment-progress-message",
                    "Запрошена отмена. Ожидайте безопасной остановки."
                );

            } else if (!data.task_active && !data.finished) {

                setText(
                    "experiment-progress-message",
                    "Активная задача не найдена. Возможно, сервер был перезапущен."
                );

            } else {

                setText(
                    "experiment-progress-message",
                    "Исследование выполняется. Не останавливайте сервер приложения."
                );

            }


            if (data.finished) {

                stopPolling();

                window.location.reload();

            }

        }


        async function pollProgress() {

            if (stopped) {

                return;

            }

            controller = new AbortController();

            const timeout = window.setTimeout(
                () => controller?.abort(),
                10000
            );

            try {

                const response = await fetch(
                    progressUrl,
                    {
                        method: "GET",

                        credentials: "same-origin",

                        cache: "no-store",

                        signal: controller.signal,

                        headers: {
                            "Accept": "application/json"
                        }
                    }
                );


                if (
                    response.redirected ||
                    response.status === 401 ||
                    response.status === 403 ||
                    response.status === 404
                ) {

                    stopPolling();

                    setText(
                        "experiment-progress-message",
                        "Доступ к эксперименту потерян. Обновите страницу."
                    );

                    return;

                }


                if (!response.ok) {

                    throw new Error(
                        "Не удалось получить прогресс."
                    );

                }


                const data = await response.json();

                failures = 0;

                updateProgress(data);

            } catch (error) {

                if (stopped) {

                    return;

                }

                failures += 1;

                setText(
                    "experiment-progress-message",
                    "Связь с сервером временно недоступна. Повторяем подключение..."
                );

            } finally {

                window.clearTimeout(timeout);

                controller = null;

                if (!stopped) {

                    const delay = failures
                        ? Math.min(
                            10000,
                            1500 * (2 ** Math.min(failures, 3))
                        )
                        : 1200;

                    timer = window.setTimeout(
                        pollProgress,
                        delay
                    );

                }

            }

        }


        if (cancelForm) {

            cancelForm.addEventListener(
                "submit",
                event => {

                    if (
                        !window.confirm(
                            "Отменить выполняющийся эксперимент?"
                        )
                    ) {

                        event.preventDefault();

                        return;

                    }

                    stopPolling();

                    if (cancelButton) {

                        cancelButton.disabled = true;

                        cancelButton.textContent =
                            "Отправка запроса...";

                    }

                }
            );

        }


        window.addEventListener(
            "pagehide",
            stopPolling
        );

        window.addEventListener(
            "pageshow",
            event => {

                if (event.persisted) {

                    window.location.reload();

                }

            }
        );


        pollProgress();

    }


    // ==================================================
    // Инициализация
    // ==================================================

    function init() {

        initExperimentForm();

        initExperimentProgress();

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
