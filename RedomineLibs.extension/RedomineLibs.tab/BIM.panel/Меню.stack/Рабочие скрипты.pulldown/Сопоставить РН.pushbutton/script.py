#! /usr/bin/env python
# -*- coding: utf-8 -*-

# Приоритет сверху вниз: используется первое точное совпадение имени РН в модели.
# Эти наборы не создаются автоматически. Списки для уровней и осей независимы.
LEVEL_WORKSET_NAMES = [
    u"03_ОВ_00_Уровни",
    u"04_ВК_00_Уровни",
    u"00_Общие уровни и сетки",
]
GRID_WORKSET_NAMES = [
    u"03_ОВ_00_Оси",
    u"04_ВК_00_Оси",
    u"00_Общие уровни и сетки",
]

import clr
clr.AddReference("RevitAPI")
clr.AddReference("RevitAPIUI")

clr.AddReference("dosymep.Revit.dll")
clr.AddReference("dosymep.Bim4Everyone.dll")

import dosymep
clr.ImportExtensions(dosymep.Revit)
clr.ImportExtensions(dosymep.Bim4Everyone)

from dosymep_libs.bim4everyone import *
from dosymep.Bim4Everyone.SharedParams import SharedParamsConfig
from dosymep.Bim4Everyone import *

from collections import namedtuple
import re
import sys
import System
from Autodesk.Revit.DB import *
from pyrevit import revit, forms
from Autodesk.Revit.DB.Mechanical import DuctSystemType
from Autodesk.Revit.DB import ConnectorElement, MEPSystemClassification
import os
from pyrevit import revit, forms
from System import Guid
from System.Windows import TextWrapping, Thickness
from System.Windows.Controls import ComboBox, TextBlock
import shutil


uiapp = __revit__  # UIApplication
app = uiapp.Application  # Application
doc = __revit__.ActiveUIDocument.Document
view = doc.ActiveView

LINK_WORKSET_MARKER = u"Связи"
CHOICE_WINDOW_XAML = os.path.join(os.path.dirname(__file__), "WorksetChoiceWindow.xaml")
WorksetChoice = namedtuple("WorksetChoice", "file_name sections candidates links create_name")
SECTION_ALIASES = {
    u"КООРД": (u"COORD", u"KOORD", u"КООРД"),
    u"АР": (u"AR", u"АР"),
    u"КР": (u"KR", u"КР"),
    u"ОВ": (u"OV", u"ОВ", u"KV", u"КВ"),
    u"ИТП": (u"ITP", u"ИТП"),
    u"ВК": (u"VK", u"ВК"),
    u"СС": (u"SS", u"СС"),
    u"ЭОМ": (u"EOM", u"ЭОМ"),
}
PARKING_ALIASES = (u"PRK", u"Паркинг")
AR_WORKSET_NAMES = {
    u"K{}".format(number): u"00_Связи_RVT_01_АР_(K{})".format(number)
    for number in range(1, 11)
}
AR_WORKSET_NAMES[u"PRK"] = u"00_Связи_RVT_01_АР_(Паркинг)"
COORD_WORKSET_NAME = u"00_Связи_RVT_00_КООРД"


class EditorReport:
    def __init__(self, doc):
        self.doc = doc
        self.edited_reports = []
        self.status_report = ''
        self.edited_report = ''

    def __get_element_editor_name(self, element):
        user_name = __revit__.Application.Username
        edited_by = element.GetParamValueOrDefault(BuiltInParameter.EDITED_BY)
        if edited_by is None:
            return None
        if edited_by.lower() in user_name.lower():
            return None
        return edited_by

    def is_element_edited(self, element):
        self.update_status = WorksharingUtils.GetModelUpdatesStatus(self.doc, element.Id)
        if self.update_status == ModelUpdatesStatus.UpdatedInCentral:
            self.status_report = "Вы владеете элементами, но ваш файл устарел. Выполните синхронизацию."

        name = self.__get_element_editor_name(element)
        if name is not None:
            if name not in self.edited_reports:
                self.edited_reports.append(name)
            return True
        return False

CONFUSABLE_CHARS = {
    u"А": u"A",
    u"В": u"B",
    u"Е": u"E",
    u"К": u"K",
    u"М": u"M",
    u"Н": u"H",
    u"О": u"O",
    u"Р": u"P",
    u"С": u"C",
    u"Т": u"T",
    u"Х": u"X",
    u"У": u"Y",
    u"Э": u"3",
}


def normalize_code(value):
    value = value.upper()
    for source, replacement in CONFUSABLE_CHARS.items():
        value = value.replace(source, replacement)
    return value


SECTION_BY_CODE = {
    normalize_code(alias): section
    for section, aliases in SECTION_ALIASES.items()
    for alias in aliases
}
PARKING_CODES = {normalize_code(alias) for alias in PARKING_ALIASES}
NAME_PART = re.compile(ur"[^\W_]+", re.UNICODE)


def get_sections(name):
    codes = set(NAME_PART.findall(normalize_code(name)))
    sections = {SECTION_BY_CODE[code] for code in codes if code in SECTION_BY_CODE}
    if u"ИТП" in sections:
        sections.discard(u"ОВ")
    if u"АР" in sections and codes & PARKING_CODES:
        sections.remove(u"АР")
        sections.add(u"АР паркинг")
    return tuple(sorted(sections))


def get_building_codes(name):
    return {
        u"K" + code[1:].lstrip(u"0")
        for code in NAME_PART.findall(normalize_code(name))
        if re.match(ur"^K[0-9]+$", code)
    }


def get_building_candidates(candidates, buildings):
    exact = []
    general = []
    for workset in candidates:
        codes = get_building_codes(workset.Name)
        if buildings & codes:
            exact.append(workset)
        elif not codes:
            general.append(workset)
    if exact or buildings.intersection(AR_WORKSET_NAMES):
        return exact
    return general


def set_link_ws(link, ws):
    param = link.get_Parameter(BuiltInParameter.ELEM_PARTITION_PARAM)
    if not param.IsReadOnly:
        param.Set(ws.Id.IntegerValue)

    link_type = link.GetElementType()
    type_param = link_type.get_Parameter(BuiltInParameter.ELEM_PARTITION_PARAM)
    if not type_param.IsReadOnly:
        type_param.Set(ws.Id.IntegerValue)


def get_current_worksets_text(links, workset_table):
    def workset_name(element):
        workset = workset_table.GetWorkset(element.WorksetId) if element is not None else None
        return workset.Name if workset is not None else u"не определён"

    instance_names = sorted(set(workset_name(link) for link in links))
    type_name = workset_name(links[0].GetElementType())
    instance_label = u"экземпляра" if len(links) == 1 else u"экземпляров"
    return u"Текущий РН {}: {}\nТекущий РН типа: {}".format(
        instance_label, u"; ".join(instance_names), type_name)


class WorksetChoiceWindow(forms.WPFWindow):
    def __init__(self, choices, summary):
        forms.WPFWindow.__init__(self, CHOICE_WINDOW_XAML)
        self.summary.Text = summary
        self.rows = []
        workset_table = doc.GetWorksetTable()
        for choice in sorted(choices, key=lambda item: item.file_name.lower()):
            label = TextBlock()
            label.Text = choice.file_name
            if len(choice.links) > 1:
                label.Text += u" (экземпляров: {})".format(len(choice.links))
            if not choice.candidates and not choice.create_name:
                label.Text += u" — подходящий РН не найден"
            label.TextWrapping = TextWrapping.Wrap
            label.Margin = Thickness(0, 0, 0, 4)
            self.choice_rows.Children.Add(label)

            current = TextBlock()
            current.Text = get_current_worksets_text(choice.links, workset_table)
            current.TextWrapping = TextWrapping.Wrap
            current.FontSize = 11
            current.Opacity = 0.75
            current.Margin = Thickness(0, 0, 0, 4)
            self.choice_rows.Children.Add(current)

            combo = ComboBox()
            options = [u"Пропустить"] + [ws.Name for ws in choice.candidates]
            if choice.create_name:
                options.append(u"Создать РН: " + choice.create_name)
            combo.ItemsSource = options
            combo.SelectedIndex = 1 if len(choice.candidates) == 1 else 0
            combo.Margin = Thickness(0, 0, 0, 12)
            self.choice_rows.Children.Add(combo)
            self.rows.append((choice, combo))
        self.apply_button.Click += self.confirm

    def confirm(self, sender, args):
        self.DialogResult = True

    def selections(self):
        for choice, combo in self.rows:
            index = combo.SelectedIndex
            workset = choice.candidates[index - 1] if 0 < index <= len(choice.candidates) else None
            create = bool(choice.create_name and index == len(choice.candidates) + 1)
            yield choice, workset, create


def get_priority_workset(names, worksets_by_name):
    for name in names:
        if name in worksets_by_name:
            return worksets_by_name[name]
    return None


def plan_datum_worksets(report, user_worksets):
    worksets_by_name = {ws.Name: ws for ws in user_worksets}
    assignments = []
    summaries = []
    for label, element_class, names in (
            (u"Уровни", Level, LEVEL_WORKSET_NAMES),
            (u"Оси", Grid, GRID_WORKSET_NAMES)):
        workset = get_priority_workset(names, worksets_by_name)
        if workset is None:
            summaries.append(u"{}: подходящий РН не найден. Приоритеты: {}. Изменений нет.".format(
                label, u"; ".join(names) if names else u"список пуст"))
            continue

        elements = FilteredElementCollector(doc).OfClass(element_class).WhereElementIsNotElementType()
        total = already = skipped = planned = 0
        for element in elements:
            total += 1
            if element.WorksetId == workset.Id:
                already += 1
                continue
            if report.is_element_edited(element):
                skipped += 1
                continue
            param = element.get_Parameter(BuiltInParameter.ELEM_PARTITION_PARAM)
            if param is None or param.IsReadOnly:
                skipped += 1
                continue
            assignments.append((param, workset))
            planned += 1
        summaries.append(
            u"{}: РН «{}» | Всего: {} | К назначению: {} | Уже в РН: {} | Пропущено: {}".format(
                label, workset.Name, total, planned, already, skipped))
    return assignments, summaries


def main():
    if not doc.IsWorkshared:
        forms.alert(u"Сопоставление РН доступно только в модели с совместной работой.",
                    title=u"Сопоставить РН")
        return

    report = EditorReport(doc)
    user_worksets = list(FilteredWorksetCollector(doc).OfKind(WorksetKind.UserWorkset))
    worksets_by_section = {}
    for ws in user_worksets:
        if LINK_WORKSET_MARKER.upper() not in ws.Name.upper():
            continue
        sections = get_sections(ws.Name)
        if len(sections) == 1:
            worksets_by_section.setdefault(sections[0], []).append(ws)

    choices_by_type = {}
    for link in FilteredElementCollector(doc).OfClass(RevitLinkInstance).ToElements():
        if report.is_element_edited(link) or report.is_element_edited(link.GetElementType()):
            continue
        type_id = link.GetTypeId().GetIdValue()
        if type_id in choices_by_type:
            choices_by_type[type_id].links.append(link)
            continue
        file_name = link.Name.split(u" : ", 1)[0]
        sections = get_sections(file_name)
        section_worksets = worksets_by_section.get(sections[0], []) if len(sections) == 1 else []
        candidates = section_worksets
        ar_code = None
        if sections == (u"АР",):
            buildings = get_building_codes(file_name)
            if len(buildings) == 1:
                ar_code = next(iter(buildings))
            if ar_code or buildings.intersection(AR_WORKSET_NAMES):
                candidates = get_building_candidates(candidates, buildings)
        elif sections == (u"АР паркинг",) and u"PRK" in NAME_PART.findall(normalize_code(file_name)):
            ar_code = u"PRK"

        create_name = AR_WORKSET_NAMES.get(ar_code) if not candidates else None
        if create_name:
            # Общий РН остаётся доступен вместо создания отдельного РН корпуса.
            candidates = [ws for ws in section_worksets if not get_building_codes(ws.Name)]
        if sections == (u"КООРД",) and not candidates:
            create_name = COORD_WORKSET_NAME
        choices_by_type[type_id] = WorksetChoice(
            file_name, sections, sorted(candidates, key=lambda ws: ws.Name), [link], create_name)

    datum_assignments, datum_summaries = plan_datum_worksets(report, user_worksets)
    datums_to_pin = []
    for element_class in (Level, Grid):
        for element in FilteredElementCollector(doc).OfClass(element_class).WhereElementIsNotElementType():
            if not element.Pinned and not report.is_element_edited(element):
                datums_to_pin.append(element)
    summary = u"Выберите РН для связей. Создание нового РН выполняется только при выборе «Создать РН»."
    summary += u"\n\n" + u"\n".join(datum_summaries)
    if report.edited_reports:
        summary += u"\nЗанятые элементы пропущены. Владельцы: " + u", ".join(report.edited_reports)
    if report.status_report:
        summary += u"\n" + report.status_report
    dialog = WorksetChoiceWindow(choices_by_type.values(), summary)
    if not dialog.ShowDialog():
        return

    assignments = []
    planned_worksets = {}
    for choice, workset, create in dialog.selections():
        if create:
            planned_worksets.setdefault(choice.create_name, []).extend(choice.links)
        elif workset is not None:
            assignments.extend((link, workset) for link in choice.links)
    if not dialog.assign_datums.IsChecked:
        datum_assignments = []
    if not dialog.pin_datums.IsChecked:
        datums_to_pin = []
    if not (assignments or planned_worksets or datum_assignments or datums_to_pin):
        return

    with revit.Transaction(u"BIM: Сопоставление РН") as transaction:
        worksets_by_name = {ws.Name: ws for ws in user_worksets}
        for name, links in sorted(planned_worksets.items()):
            workset = worksets_by_name.get(name)
            if workset is None:
                workset = Workset.Create(doc, name)
                worksets_by_name[name] = workset
            assignments.extend((link, workset) for link in links)
        for link, workset in assignments:
            set_link_ws(link, workset)
        for param, workset in datum_assignments:
            # WorksetId — отдельный тип Revit API, не ElementId.
            if not param.Set(workset.Id.IntegerValue):
                raise Exception(u"Не удалось назначить рабочий набор «{}».".format(workset.Name))
        for element in datums_to_pin:
            element.Pinned = True
    if transaction.status != TransactionStatus.Committed:
        forms.alert(u"Revit не подтвердил транзакцию. Изменения не применены.",
                    title=u"Сопоставить РН")


main()
