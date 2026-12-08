from collections.abc import Iterable
from pathlib import PureWindowsPath

from app.models.file_object import FileObject

from app.services.lifecycle.constants import (
    DataCategory,
    CATEGORY_TITLES,
    CATEGORY_EXTENSIONS,
    BYTES_PER_KIB,
    BYTES_PER_MIB,
)


class CategoryError(ValueError):
    """Ошибка категоризации объектов данных."""


def build_extension_index():
    """Формирование индекса расширений файлов."""

    extension_index = {}

    for category, extensions in CATEGORY_EXTENSIONS.items():

        for extension in extensions:

            normalized_extension = extension.casefold()

            if normalized_extension in extension_index:
                raise CategoryError(
                    "Расширение относится к нескольким "
                    f"категориям: {normalized_extension}"
                )

            extension_index[normalized_extension] = category

    return extension_index


EXTENSION_INDEX = build_extension_index()


SORTED_EXTENSIONS = tuple(
    sorted(
        EXTENSION_INDEX,
        key=lambda extension: (
            -len(extension),
            extension
        )
    )
)


def normalize_extension(extension):
    """Нормализация расширения файла."""

    if extension is None:
        return ""

    if not isinstance(extension, str):
        raise CategoryError(
            "Расширение файла должно быть строкой."
        )

    extension = extension.strip().casefold()

    if not extension:
        return ""

    if not extension.startswith("."):
        extension = "." + extension

    return extension


def normalize_category(category):
    """Проверка и нормализация категории."""

    if isinstance(category, DataCategory):
        return category

    if not isinstance(category, str):
        raise CategoryError(
            "Некорректная категория данных."
        )

    try:
        return DataCategory(
            category.strip().casefold()
        )

    except ValueError as error:
        raise CategoryError(
            f"Неизвестная категория данных: {category}"
        ) from error


def get_category_title(category):
    """Получение отображаемого названия категории."""

    category = normalize_category(category)

    return CATEGORY_TITLES[category]


def get_category_choices():
    """Получение списка категорий для форм."""

    return [
        (
            category.value,
            CATEGORY_TITLES[category]
        )
        for category in DataCategory
    ]


def get_category_extensions(category):
    """Получение расширений выбранной категории."""

    category = normalize_category(category)

    return tuple(
        sorted(
            CATEGORY_EXTENSIONS[category]
        )
    )


def classify_extension(extension):
    """Определение категории по расширению."""

    extension = normalize_extension(extension)

    return EXTENSION_INDEX.get(
        extension,
        DataCategory.OTHER
    )


def classify_filename(filename):
    """Определение категории по имени файла."""

    if not isinstance(filename, str):
        raise CategoryError(
            "Имя файла должно быть строкой."
        )

    if not filename.strip():
        raise CategoryError(
            "Имя файла не может быть пустым."
        )

    normalized_name = (
        PureWindowsPath(filename)
        .name
        .casefold()
    )

    for extension in SORTED_EXTENSIONS:

        if (
            normalized_name.endswith(extension)
            and len(normalized_name) > len(extension)
        ):
            return EXTENSION_INDEX[extension]

    return DataCategory.OTHER


def classify_file_object(file_object):
    """Категоризация объекта инвентаризации."""

    if not isinstance(file_object, FileObject):
        raise CategoryError(
            "Ожидается объект модели FileObject."
        )

    if not file_object.is_file:
        raise CategoryError(
            "Категоризация доступна только для файлов."
        )

    return classify_filename(file_object.name)


def is_eligible_for_lifecycle(file_object):
    """Предварительная проверка пригодности файла."""

    if not isinstance(file_object, FileObject):
        return False

    if not file_object.is_file:
        return False

    if not file_object.is_automatic:
        return False

    if not file_object.is_present:
        return False

    if file_object.source is None:
        return False

    if not file_object.source.is_active:
        return False

    if file_object.size_bytes is None:
        return False

    if (
        isinstance(file_object.size_bytes, bool)
        or not isinstance(file_object.size_bytes, int)
        or file_object.size_bytes < 0
    ):
        return False

    checksum = file_object.checksum

    if not isinstance(checksum, str):
        return False

    if len(checksum) != 64:
        return False

    if any(
        character not in "0123456789abcdefABCDEF"
        for character in checksum
    ):
        return False

    return True


def build_category_info(file_object):
    """Формирование сведений о категории файла."""

    category = classify_file_object(file_object)

    return {
        "file_object_id": file_object.id,
        "category": category.value,
        "category_title": get_category_title(category),
        "eligible_for_lifecycle": (
            is_eligible_for_lifecycle(file_object)
        ),
    }


def build_category_distribution(
    file_objects: Iterable[FileObject],
    eligible_only=True
):
    """Распределение количества и объёма по категориям."""

    if not isinstance(eligible_only, bool):
        raise CategoryError(
            "Некорректный режим фильтрации."
        )

    distribution = {
        category: {
            "category": category.value,
            "category_title": (
                get_category_title(category)
            ),
            "files_count": 0,
            "size_bytes": 0,
        }
        for category in DataCategory
    }

    total_files = 0
    total_size_bytes = 0

    seen_ids = set()

    for file_object in file_objects:

        if not isinstance(file_object, FileObject):
            raise CategoryError(
                "Обнаружен некорректный объект данных."
            )

        if not file_object.is_file:
            continue

        if (
            eligible_only
            and not is_eligible_for_lifecycle(file_object)
        ):
            continue

        if file_object.id is not None:

            if file_object.id in seen_ids:
                continue

            seen_ids.add(file_object.id)

        size_bytes = file_object.size_bytes

        if (
            isinstance(size_bytes, bool)
            or not isinstance(size_bytes, int)
            or size_bytes < 0
        ):
            raise CategoryError(
                "Обнаружен некорректный размер файла."
            )

        category = classify_file_object(file_object)

        distribution[category]["files_count"] += 1
        distribution[category]["size_bytes"] += size_bytes

        total_files += 1
        total_size_bytes += size_bytes

    items = []

    for item in distribution.values():

        item["size_kib"] = (
            item["size_bytes"] / BYTES_PER_KIB
        )

        item["size_mib"] = (
            item["size_bytes"] / BYTES_PER_MIB
        )

        item["files_percent"] = (
            item["files_count"] / total_files * 100
            if total_files
            else 0.0
        )

        item["size_percent"] = (
            item["size_bytes"] / total_size_bytes * 100
            if total_size_bytes
            else 0.0
        )

        items.append(item)

    items.sort(
        key=lambda item: (
            -item["size_bytes"],
            -item["files_count"],
            item["category"]
        )
    )

    return {
        "total_files": total_files,
        "total_size_bytes": total_size_bytes,
        "total_size_kib": (
            total_size_bytes / BYTES_PER_KIB
        ),
        "total_size_mib": (
            total_size_bytes / BYTES_PER_MIB
        ),
        "categories_count": sum(
            item["files_count"] > 0
            for item in items
        ),
        "categories": items,
    }