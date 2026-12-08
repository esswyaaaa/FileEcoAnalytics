
/**
 * FileEco Analytics
 * Automatic archiving interface
 */

"use strict";

document.addEventListener("DOMContentLoaded", () => {

    const form = document.getElementById(
        "automatic-archive-form"
    );

    const executeButton = document.getElementById(
        "automatic-archive-execute"
    );

    const confirmation = document.getElementById(
        "confirmed"
    );

    const loading = document.getElementById(
        "automatic-archive-loading"
    );

    let submitting = false;


    // -----------------------------------------------------
    // Confirmation
    // -----------------------------------------------------

    function updateExecutionState() {

        if (!executeButton || !confirmation) {
            return;
        }

        executeButton.disabled =
            submitting || !confirmation.checked;

    }

    if (confirmation) {

        confirmation.addEventListener(
            "change",
            updateExecutionState
        );

        updateExecutionState();

    }


    // -----------------------------------------------------
    // Form submission
    // -----------------------------------------------------

    if (form) {

        form.addEventListener("submit", (event) => {

            if (submitting) {

                event.preventDefault();

                return;

            }

            const submitter = event.submitter;

            if (!submitter) {

                event.preventDefault();

                return;

            }

            const isExecution =
                submitter.id ===
                "automatic-archive-execute";

            if (isExecution) {

                if (
                    !confirmation ||
                    !confirmation.checked
                ) {

                    event.preventDefault();

                    return;

                }

                const accepted = window.confirm(
                    "Будет выполнено физическое " +
                    "архивирование согласованных файлов. " +
                    "Исходные файлы будут удалены " +
                    "после проверки архивов.\n\n" +
                    "Продолжить?"
                );

                if (!accepted) {

                    event.preventDefault();

                    return;

                }

            }

            submitting = true;

            form.setAttribute(
                "aria-busy",
                "true"
            );

            if (loading) {
                loading.hidden = false;
            }

            // Не отключаем кнопку до формирования
            // данных POST-запроса, чтобы сохранить
            // её имя и значение.

            form.classList.add("is-submitting");

        });

    }


    // -----------------------------------------------------
    // Local table filtering
    // -----------------------------------------------------

    const search = document.getElementById(
        "automatic-archive-search"
    );

    const statusFilter = document.getElementById(
        "automatic-archive-status"
    );

    const rows = Array.from(
        document.querySelectorAll(
            "[data-auto-archive-row]"
        )
    );

    const empty = document.getElementById(
        "automatic-archive-empty"
    );

    function filterRows() {

        const query = search
            ? search.value.trim().toLowerCase()
            : "";

        const selectedStatus = statusFilter
            ? statusFilter.value
            : "";

        let visibleCount = 0;

        rows.forEach((row) => {

            const text = row.textContent.toLowerCase();

            const status = row.dataset.status || "";

            const matchesQuery =
                !query || text.includes(query);

            const matchesStatus =
                !selectedStatus ||
                status === selectedStatus;

            const visible =
                matchesQuery && matchesStatus;

            row.hidden = !visible;

            if (visible) {
                visibleCount += 1;
            }

        });

        if (empty) {
            empty.hidden = visibleCount > 0;
        }

    }

    if (search) {

        search.addEventListener(
            "input",
            filterRows
        );

    }

    if (statusFilter) {

        statusFilter.addEventListener(
            "change",
            filterRows
        );

    }


    // -----------------------------------------------------
    // Browser history restoration
    // -----------------------------------------------------

    window.addEventListener("pageshow", () => {

        submitting = false;

        if (form) {

            form.removeAttribute("aria-busy");

            form.classList.remove("is-submitting");

        }

        if (loading) {
            loading.hidden = true;
        }

        updateExecutionState();

    });

});
