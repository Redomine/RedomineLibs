# -*- coding: utf-8 -*-
"""Convert placed nested families before saving the prepared RFA.

Like the standalone unshare command, load renamed non-shared copies and
replace symbols by type name. Traverse non-shared containers as well.
The caller must have no open transaction and discard the RFA on failure.
"""
import os
import re
import shutil
import tempfile
from stage_timing import timed_call, timed_stage, timing_note

import clr
import dosymep
from Autodesk.Revit.DB import (BuiltInParameter, Family, FamilyInstance,
                              FamilySource, FilteredElementCollector,
                              IFamilyLoadOptions, SaveAsOptions, Transaction,
                              ElementId, TransactionStatus)

clr.ImportExtensions(dosymep.Revit)
SUFFIX = u"(Не общее)"


class OverwriteOptions(IFamilyLoadOptions):
    def OnFamilyFound(self, family_in_use, overwrite_parameter_values):
        overwrite_parameter_values.Value = True
        return True

    def OnSharedFamilyFound(self, shared_family, family_in_use, source,
                            overwrite_parameter_values):
        source.Value = FamilySource.Family
        overwrite_parameter_values.Value = True
        return True


def _commit(transaction):
    if transaction.Commit() != TransactionStatus.Committed:
        raise RuntimeError(u"Revit не сохранил изменения вложенных семейств.")


def _type_name(symbol):
    parameter = symbol.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM)
    name = parameter.AsString() or parameter.AsValueString() if parameter else None
    if not name:
        raise RuntimeError(u"Не удалось прочитать имя типа {}".format(symbol.Id.GetIdValue()))
    return name


def _replace(document, replacements):
    """Replace all source families on this level with one collector/commit."""
    symbols_by_source = {}
    for source_name, target_id in replacements.items():
        target = document.GetElement(target_id)
        symbols = {}
        for identifier in target.GetFamilySymbolIds():
            symbol = document.GetElement(identifier)
            symbols[_type_name(symbol)] = symbol
        if source_name not in symbols and target.Name in symbols:
            symbols[source_name] = symbols[target.Name]
        symbols_by_source[source_name] = symbols
    count = 0
    with Transaction(document, u"Замена общих вложений на необщие") as transaction:
        timed_call(u"Начало транзакции замены: {}".format(document.Title), transaction.Start)
        with timed_stage(u"Сбор экземпляров для замены: {}".format(document.Title)):
            instances = list(FilteredElementCollector(document).OfClass(FamilyInstance))
        for instance in instances:
            source_name = instance.Symbol.Family.Name
            symbols = symbols_by_source.get(source_name)
            if symbols is None:
                continue
            if instance.GroupId != ElementId.InvalidElementId:
                raise RuntimeError(u"Вложение {} находится в группе.".format(instance.Id.GetIdValue()))
            name = _type_name(instance.Symbol)
            if name not in symbols:
                raise RuntimeError(u"В необщей копии {} отсутствует тип {}.".format(source_name, name))
            symbol = symbols[name]
            if not symbol.IsActive:
                timed_call(u"Активация типа: {} / {}".format(source_name, name), symbol.Activate)
            with timed_stage(u"Замена типа: {} / {} / ID {}".format(
                    document.Title, source_name, instance.Id.GetIdValue())):
                instance.Symbol = symbol
            count += 1
        timed_call(u"Commit всех замен: {}".format(document.Title), _commit, transaction)
    return count


def make_all_nested_not_shared(document):
    """Return the number of replaced instances, including nested levels."""
    families = {}
    with timed_stage(u"Сбор вложенных семейств: {}".format(document.Title)):
        for instance in FilteredElementCollector(document).OfClass(FamilyInstance):
            family = instance.Symbol.Family
            families[family.Id.GetIdValue()] = (family.Id, family.Name)
    if not families:
        timing_note(u"{}: вложений нет, обработка не требуется.".format(document.Title))
        return 0
    # Snapshot flags once; a non-shared container may still hide shared children.
    candidates = []
    for identifier, name in sorted(families.values(), key=lambda item: item[1]):
        family = document.GetElement(identifier)
        shared = family.get_Parameter(BuiltInParameter.FAMILY_SHARED)
        is_shared = shared is not None and shared.AsInteger() == 1
        if is_shared or family.IsEditable:
            candidates.append((identifier, name, is_shared))
    timing_note(u"{}: семейств {}; общих {}; контейнеров для проверки {}.".format(
        document.Title, len(families), sum(1 for item in candidates if item[2]),
        sum(1 for item in candidates if not item[2])))
    if not candidates:
        return 0
    replacements = {}
    count = 0
    for identifier, name, is_shared in candidates:
        family = document.GetElement(identifier)
        if not family.IsEditable:
            if is_shared:
                raise RuntimeError(u"Общее вложение {} недоступно для редактирования.".format(name))
            continue
        child = None
        folder = None
        label = u"{} -> {}".format(document.Title, name)
        try:
            child = timed_call(u"EditFamily: {}".format(label), document.EditFamily, family)
            nested_count = timed_call(u"Обход вложений: {}".format(label), make_all_nested_not_shared, child)
            count += nested_count
            if not is_shared and not nested_count:
                continue
            target_name = name
            if is_shared:
                parameter = child.OwnerFamily.get_Parameter(BuiltInParameter.FAMILY_SHARED)
                if parameter is None or parameter.IsReadOnly:
                    raise RuntimeError(u"У {} недоступен параметр «Общее».".format(name))
                with Transaction(child, u"Снять флаг «Общее»") as transaction:
                    timed_call(u"Начало транзакции снятия Общего: {}".format(label), transaction.Start)
                    timed_call(u"Снятие флага Общее: {}".format(label), parameter.Set, 0)
                    timed_call(u"Commit снятия Общего: {}".format(label), _commit, transaction)
                target_name = name + SUFFIX
                if any(item.Name == target_name for item in
                       FilteredElementCollector(document).OfClass(Family)):
                    raise RuntimeError(u"Семейство {} уже существует; замена неоднозначна.".format(target_name))
                folder = tempfile.mkdtemp(prefix="RedomineLibs_")
                filename = re.sub(u'[<>:"/\\\\|?*]', u"_", target_name).rstrip(u" .")
                options = SaveAsOptions()
                options.OverwriteExistingFile = True
                timed_call(u"SaveAs необщей копии: {}".format(label), child.SaveAs,
                           os.path.join(folder, filename + u".rfa"), options)
            loaded = timed_call(u"LoadFamily: {}".format(label), child.LoadFamily, document, OverwriteOptions())
            if loaded is None:
                raise RuntimeError(u"Не удалось загрузить вложение {}.".format(target_name))
            if is_shared:
                replacements[name] = loaded.Id
        except Exception as error:
            raise RuntimeError(u"Вложение {}: {}".format(name, error))
        finally:
            if child is not None:
                timed_call(u"Close вложения: {}".format(label), child.Close, False)
            if folder is not None:
                timed_call(u"Удаление временной копии: {}".format(label), shutil.rmtree, folder)
    if replacements:
        count += timed_call(u"Пакетная замена экземпляров: {}".format(document.Title),
                            _replace, document, replacements)
    return count
