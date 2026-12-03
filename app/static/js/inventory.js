/**
 * FileEco Analytics
 * Inventory interactions
 */

(() => {
    "use strict";

    const COPY_FEEDBACK_DURATION = 2000;

    const feedbackTimers = new WeakMap();

    let deleteDialog = null;
    let activeDeleteLink = null;
    let activeRequest = null;


    /* ==============================================
       1. Уведомления
       ============================================== */

    function notify(type, message) {

        const toast = window.FileEcoToast;

        if (toast && typeof toast[type] === "function") {

            toast[type](message);

        }

    }


    /* ==============================================
       2. Копирование контрольных сумм
       ============================================== */

    async function copyText(text) {

        if (!text) {
            throw new Error("Отсутствует текст.");
        }

        if (navigator.clipboard && window.isSecureContext) {

            try {

                await navigator.clipboard.writeText(text);

                return;

            } catch (error) {

                // Используем резервный способ копирования.

            }

        }

        const activeElement = document.activeElement;

        const textarea = document.createElement("textarea");

        textarea.value = text;

        textarea.setAttribute("readonly", "");

        textarea.style.position = "fixed";
        textarea.style.top = "0";
        textarea.style.left = "-9999px";
        textarea.style.opacity = "0";

        document.body.appendChild(textarea);

        try {

            textarea.select();

            textarea.setSelectionRange(
                0,
                textarea.value.length
            );

            if (!document.execCommand("copy")) {

                throw new Error(
                    "Браузер не разрешил копирование."
                );

            }

        } finally {

            textarea.remove();

            if (
                activeElement &&
                typeof activeElement.focus === "function"
            ) {

                activeElement.focus({
                    preventScroll: true
                });

            }

        }

    }


    function announce(message) {

        const status = document.getElementById(
            "inventory-copy-status"
        );

        if (status) {

            status.textContent = message;

        }

    }


    function resetCopyButton(button) {

        const defaultIcon = button.querySelector(
            "[data-copy-default]"
        );

        const successIcon = button.querySelector(
            "[data-copy-success]"
        );

        button.classList.remove("is-copied");

        if (defaultIcon) {
            defaultIcon.hidden = false;
        }

        if (successIcon) {
            successIcon.hidden = true;
        }

        button.title = "Копировать SHA-256";

        feedbackTimers.delete(button);

    }


    function clearCopyTimer(button) {

        const timer = feedbackTimers.get(button);

        if (timer) {

            window.clearTimeout(timer);

            feedbackTimers.delete(button);

        }

    }


    function scheduleCopyReset(button) {

        const timer = window.setTimeout(() => {

            resetCopyButton(button);

        }, COPY_FEEDBACK_DURATION);

        feedbackTimers.set(button, timer);

    }


    function showCopiedState(button) {

        clearCopyTimer(button);

        const defaultIcon = button.querySelector(
            "[data-copy-default]"
        );

        const successIcon = button.querySelector(
            "[data-copy-success]"
        );

        button.classList.add("is-copied");

        if (defaultIcon) {
            defaultIcon.hidden = true;
        }

        if (successIcon) {
            successIcon.hidden = false;
        }

        button.title = "Скопировано";

        announce(
            "Контрольная сумма SHA-256 скопирована."
        );

        notify(
            "success",
            "Контрольная сумма скопирована."
        );

        scheduleCopyReset(button);

    }


    function showCopyError(button) {

        clearCopyTimer(button);

        resetCopyButton(button);

        button.title = "Не удалось скопировать";

        const message =
            "Не удалось скопировать контрольную сумму. " +
            "Скопируйте её вручную.";

        announce(message);

        notify("error", message);

        const details = button
            .closest(".checksum-preview")
            ?.querySelector("details");

        if (details) {

            details.open = true;

        }

        scheduleCopyReset(button);

    }


    async function handleCopy(button) {

        if (button.disabled) {
            return;
        }

        const text = button.dataset.inventoryCopy;

        if (!text) {
            return;
        }

        button.disabled = true;

        try {

            await copyText(text);

            showCopiedState(button);

        } catch (error) {

            showCopyError(button);

        } finally {

            button.disabled = false;

        }

    }


    /* ==============================================
       3. Создание SVG-иконки закрытия
       ============================================== */

    function createCloseIcon() {

        const namespace = "http://www.w3.org/2000/svg";

        const svg = document.createElementNS(
            namespace,
            "svg"
        );

        svg.setAttribute("width", "20");
        svg.setAttribute("height", "20");
        svg.setAttribute("viewBox", "0 0 24 24");
        svg.setAttribute("fill", "none");
        svg.setAttribute("stroke", "currentColor");
        svg.setAttribute("stroke-width", "1.75");
        svg.setAttribute("stroke-linecap", "round");
        svg.setAttribute("aria-hidden", "true");
        svg.setAttribute("class", "svg-icon");

        const path = document.createElementNS(
            namespace,
            "path"
        );

        path.setAttribute(
            "d",
            "M18 6 6 18 M6 6l12 12"
        );

        svg.appendChild(path);

        return svg;

    }


    /* ==============================================
       4. Создание модального окна
       ============================================== */

    function createDeleteDialog() {

        if (deleteDialog) {

            return deleteDialog;

        }

        const dialog = document.createElement("dialog");

        dialog.className = "object-delete-dialog";

        dialog.setAttribute(
            "aria-label",
            "Подтверждение удаления объекта"
        );

        const closeButton = document.createElement(
            "button"
        );

        closeButton.type = "button";

        closeButton.className =
            "icon-btn object-delete-close";

        closeButton.setAttribute(
            "aria-label",
            "Закрыть окно"
        );

        closeButton.title = "Закрыть";

        closeButton.appendChild(createCloseIcon());

        closeButton.addEventListener("click", () => {

            dialog.close();

        });


        const content = document.createElement("div");

        content.className = "object-delete-content";

        content.setAttribute(
            "data-dialog-content",
            ""
        );

        dialog.append(closeButton, content);


        dialog.addEventListener("close", () => {

            if (activeRequest) {

                activeRequest.abort();

                activeRequest = null;

            }

            content.replaceChildren();

            document.body.classList.remove(
                "has-object-dialog"
            );

            if (activeDeleteLink?.isConnected) {

                activeDeleteLink.focus({
                    preventScroll: true
                });

            }

            activeDeleteLink = null;

        });


        dialog.addEventListener("click", (event) => {

            if (event.target !== dialog) {
                return;
            }

            const rect = dialog.getBoundingClientRect();

            const outside =
                event.clientX < rect.left ||
                event.clientX > rect.right ||
                event.clientY < rect.top ||
                event.clientY > rect.bottom;

            if (outside) {

                dialog.close();

            }

        });

        document.body.appendChild(dialog);

        deleteDialog = dialog;

        return dialog;

    }


    /* ==============================================
       5. Состояние загрузки
       ============================================== */

    function showDialogLoading(content) {

        const wrapper = document.createElement("div");

        wrapper.className = "object-dialog-loading";

        wrapper.setAttribute("role", "status");

        const spinner = document.createElement("span");

        spinner.className = "spinner";

        spinner.setAttribute("aria-hidden", "true");

        const title = document.createElement("strong");

        title.textContent = "Загрузка формы";

        const description = document.createElement("p");

        description.textContent =
            "Подготавливаем данные объекта...";

        wrapper.append(
            spinner,
            title,
            description
        );

        content.replaceChildren(wrapper);

    }


    /* ==============================================
       6. Подтверждение удаления
       ============================================== */

    function initializeDeleteForm(form) {

        const checkbox = form.querySelector(
            'input[name="confirm"]'
        );

        const submitButton = form.querySelector(
            "[data-delete-submit]"
        );

        if (!checkbox || !submitButton) {

            throw new Error(
                "Форма подтверждения имеет неверную структуру."
            );

        }

        function updateSubmitState() {

            submitButton.disabled = !checkbox.checked;

        }

        checkbox.addEventListener(
            "change",
            updateSubmitState
        );

        form.addEventListener("submit", (event) => {

            if (!checkbox.checked) {

                event.preventDefault();

                updateSubmitState();

                checkbox.focus();

            }

        });

        updateSubmitState();

    }


    /* ==============================================
       7. Загрузка формы удаления
       ============================================== */

    async function openDeleteDialog(link) {

        const url = new URL(
            link.href,
            window.location.href
        );

        if (url.origin !== window.location.origin) {

            window.location.assign(link.href);

            return;

        }

        if (
            typeof HTMLDialogElement === "undefined" ||
            typeof HTMLDialogElement.prototype.showModal
                !== "function"
        ) {

            window.location.assign(url.href);

            return;

        }

        const dialog = createDeleteDialog();

        if (dialog.open) {
            return;
        }

        const content = dialog.querySelector(
            "[data-dialog-content]"
        );

        activeDeleteLink = link;

        showDialogLoading(content);

        dialog.showModal();

        document.body.classList.add(
            "has-object-dialog"
        );

        const controller = new AbortController();

        activeRequest = controller;

        const timeout = window.setTimeout(() => {

            controller.abort();

        }, 15000);

        try {

            const response = await fetch(url.href, {

                method: "GET",

                credentials: "same-origin",

                cache: "no-store",

                headers: {
                    "Accept": "text/html"
                },

                signal: controller.signal

            });

            if (controller.signal.aborted || !dialog.open) {

                return;

            }

            if (response.redirected) {

                window.location.assign(response.url);

                return;

            }

            if (!response.ok) {

                throw new Error(
                    `Ошибка HTTP ${response.status}`
                );

            }

            const html = await response.text();

            if (controller.signal.aborted || !dialog.open) {

                return;

            }

            const parser = new DOMParser();

            const page = parser.parseFromString(
                html,
                "text/html"
            );

            const deleteContent = page.querySelector(
                "[data-delete-content]"
            );

            if (!deleteContent) {

                throw new Error(
                    "Не удалось получить форму удаления."
                );

            }

            const importedContent = document.importNode(
                deleteContent,
                true
            );

            const form = importedContent.querySelector(
                "[data-delete-form]"
            );

            if (!form) {

                throw new Error(
                    "Форма удаления отсутствует."
                );

            }

            const action = new URL(
                form.getAttribute("action") || url.href,
                url.href
            );

            if (action.origin !== window.location.origin) {

                throw new Error(
                    "Недопустимый адрес формы."
                );

            }

            form.action = action.href;

            form.method = "POST";

            initializeDeleteForm(form);


            const cancelButton = importedContent.querySelector(
                "[data-delete-cancel]"
            );

            if (cancelButton) {

                cancelButton.addEventListener(
                    "click",
                    (event) => {

                        event.preventDefault();

                        dialog.close();

                    }
                );

            }

            content.replaceChildren(importedContent);

            const heading = importedContent.querySelector(
                "#delete-object-title"
            );

            if (heading) {

                heading.setAttribute("tabindex", "-1");

                dialog.setAttribute(
                    "aria-labelledby",
                    heading.id
                );

                heading.focus({
                    preventScroll: true
                });

            }

        } catch (error) {

            if (!dialog.open || activeRequest !== controller) {

                return;

            }

            dialog.close();

            notify(
                "warning",
                "Открываем отдельную страницу подтверждения."
            );

            window.location.assign(url.href);

        } finally {

            window.clearTimeout(timeout);

            if (activeRequest === controller) {

                activeRequest = null;

            }

        }

    }


    /* ==============================================
       8. Обработчики событий
       ============================================== */

    document.addEventListener("click", (event) => {

        if (!(event.target instanceof Element)) {

            return;

        }

        const copyButton = event.target.closest(
            "[data-inventory-copy]"
        );

        if (copyButton) {

            handleCopy(copyButton);

            return;

        }

        const deleteLink = event.target.closest(
            "a.inventory-icon-delete"
        );

        if (!deleteLink) {

            return;

        }

        if (
            event.defaultPrevented ||
            event.button !== 0 ||
            event.ctrlKey ||
            event.metaKey ||
            event.shiftKey ||
            event.altKey
        ) {

            return;

        }

        event.preventDefault();

        openDeleteDialog(deleteLink).catch(() => {

            if (deleteDialog?.open) {

                deleteDialog.close();

            }

            window.location.assign(deleteLink.href);

        });

    });


    window.addEventListener("pagehide", () => {

        if (activeRequest) {

            activeRequest.abort();

            activeRequest = null;

        }

        if (deleteDialog?.open) {

            deleteDialog.close();

        }

    });

})();