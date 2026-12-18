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
from System.Windows import Visibility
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


def matches_workset(choice, ws):
    return (choice.links[0].GetElementType().WorksetId == ws.Id
            and all(link.WorksetId == ws.Id for link in choice.links))


def set_link_ws(link, ws, require_transfer=False):
    for element in (link, link.GetElementType()):
        if element.WorksetId == ws.Id:
            continue
        param = element.get_Parameter(BuiltInParameter.ELEM_PARTITION_PARAM)
        changed = param is not None and not param.IsReadOnly and param.Set(ws.Id.IntegerValue)
        if require_transfer and not changed:
            raise Exception(u"Не удалось перенести связь «{}» в «{}». Переименование отменено.".format(
                link.Name, ws.Name))


def get_current_worksets_text(links, workset_table):
    def workset_name(element):
        workset = workset_table.GetWorkset(element.WorksetId)
        return workset.Name if workset is not None else u"не определён"

    instance_names = sorted(set(workset_name(link) for link in links))
    type_name = workset_name(links[0].GetElementType())
    if instance_names == [type_name]:
        return type_name
    return u"Экземпляры: {}\nТип: {}".format(u"; ".join(instance_names), type_name)


RENAME_ACTION = u"Перенести и переименовать РН"


def rename_error(ws, name, renames, owners):
    if ws is None:
        return u"Выберите целевой рабочий набор."
    if name == ws.Name:
        return u"Укажите новое имя выбранного набора."
    error = new_workset_error(name)
    if error:
        return error
    if renames.setdefault(ws.Name, name) != name:
        return u"Для этого набора указаны разные новые имена."
    if owners.setdefault(name.lower(), ws.Name) != ws.Name:
        return u"Это имя уже выбрано для другого набора."
    return u""


def new_workset_error(name):
    if not name:
        return u"Введите имя рабочего набора."
    if not NamingUtils.IsValidName(name):
        return u"В имени есть недопустимые символы."
    if not WorksetTable.IsWorksetNameUnique(doc, name):
        return u"Рабочий набор с таким именем уже существует."
    return u""


class WorksetChoiceWindow(forms.WPFWindow):
    def __init__(self, choices, summary, datum_plan, datum_count, pin_count, link_pin_count, parking_worksets):
        forms.WPFWindow.__init__(self, CHOICE_WINDOW_XAML)
        self.summary.Text = summary
        self.datum_plan.Text = datum_plan
        self.datum_count = datum_count
        self.pin_count = pin_count
        self.link_pin_count = link_pin_count
        self.pin_links.IsEnabled = self.pin_links.IsChecked = bool(link_pin_count)
        self.pin_links.Content = u"Закрепить связи ({})".format(link_pin_count)
        self.assign_datums.IsEnabled = self.assign_datums.IsChecked = bool(datum_count)
        self.pin_datums.IsEnabled = bool(pin_count)
        self.pin_datums.Content = u"Закрепить незакреплённые уровни и оси ({})".format(pin_count)
        self.rows = []
        workset_table = doc.GetWorksetTable()
        for choice in sorted(choices, key=lambda item: item.file_name.lower()):
            candidates = choice.candidates
            # Паркинг доступен вручную и не влияет на рекомендацию по корпусу.
            if choice.sections == (u"АР",):
                candidates = candidates + parking_worksets
            alternatives = [ws for ws in candidates if not matches_workset(choice, ws)]
            matched = len(alternatives) < len(candidates)
            suggested = choice.candidates[0] if len(choice.candidates) == 1 and not matched else None
            choice = choice._replace(candidates=alternatives)
            row = self.Resources["LinkRow"].LoadContent()
            label = row.FindName("file_label")
            label.Text = choice.file_name
            if len(choice.links) > 1:
                label.Text += u" (экземпляров: {})".format(len(choice.links))
            row.FindName("current_label").Text = get_current_worksets_text(choice.links, workset_table)
            combo = row.FindName("target")
            hint = row.FindName("hint")
            missing = not matched and not choice.candidates and not choice.create_name
            options = [u"Оставить как есть"] + [u"Перенести в «{}»".format(ws.Name) for ws in choice.candidates]
            if missing:
                hint.Text = u"Подходящий набор не найден."
            elif choice.create_name:
                options.append(u"Создать и назначить «{}»".format(choice.create_name))
                hint.Text = u"Отдельный набор «{}» отсутствует.".format(choice.create_name)
            elif len(choice.candidates) > 1 and not matched and suggested is None:
                hint.Text = u"Подходят несколько наборов. Выберите один для переноса."
            else:
                hint.Visibility = Visibility.Collapsed
            if choice.candidates:
                options.append(RENAME_ACTION)
            options.append(u"Создать новый РН")
            combo.ItemsSource = options
            combo.SelectedIndex = 1 if suggested is not None else 0
            combo.ToolTip = u"\n".join(options)
            if matched:
                self.matched_rows.Children.Add(row)
            elif missing:
                self.missing_rows.Children.Add(row)
            else:
                self.choice_rows.Children.Add(row)
            name_box = row.FindName("new_name")
            name_box.Tag = name_box.Text = suggested.Name if suggested is not None else u""
            target = row.FindName("rename_target")
            target.ItemsSource = [ws.Name for ws in choice.candidates]
            if len(choice.candidates) == 1 or suggested is not None:
                target.SelectedIndex = 0
                row.FindName("rename_name").Text = choice.candidates[0].Name
            self.rows.append((choice, combo, name_box, row))
            target.SelectionChanged += self.update_preview
            row.FindName("rename_name").TextChanged += self.update_preview
            combo.SelectionChanged += self.update_preview
            name_box.TextChanged += self.update_preview

        for group, panel, title in (
                (self.matched_group, self.matched_rows, u"Уже в подходящем наборе"),
                (self.missing_group, self.missing_rows, u"Не удалось подобрать набор")):
            group.Header = u"{} ({})".format(title, panel.Children.Count)
            if not panel.Children.Count:
                group.Visibility = Visibility.Collapsed
        count = self.choice_rows.Children.Count
        if count:
            self.heading.Text = u"Проверьте назначения для связей ({})".format(count)
            self.instructions.Text = u"Наборы подобраны по имени файла. Чтобы пропустить связь, выберите «Оставить как есть»."
        else:
            self.heading.Text = u"Нет предложений по переносу связей"
            self.instructions.Text = u"Проверьте настройки рабочих наборов и закрепления внизу окна."
        for checkbox in (self.assign_datums, self.pin_datums, self.pin_links):
            checkbox.Checked += self.update_preview
            checkbox.Unchecked += self.update_preview
        self.update_preview()
        self.apply_button.Click += self.confirm

    def update_preview(self, sender=None, args=None):
        invalid = []
        renames = {}
        owners = {name.lower(): None for choice, ws, name in self.selections() if ws is None and name}
        for choice, combo, box, row in self.rows:
            index = combo.SelectedIndex
            custom = index == combo.Items.Count - 1
            rename = combo.SelectedItem == RENAME_ACTION
            target = row.FindName("rename_target")
            rename_box = row.FindName("rename_name")
            if sender == combo and 0 < index <= len(choice.candidates):
                target.SelectedIndex = index - 1
                if box.Text == box.Tag:
                    box.Tag = box.Text = choice.candidates[index - 1].Name
            if sender == target and target.SelectedIndex >= 0:
                rename_box.Text = target.SelectedItem
            row.FindName("name_panel").Visibility = Visibility.Visible if custom else Visibility.Collapsed
            row.FindName("rename_panel").Visibility = Visibility.Visible if rename else Visibility.Collapsed
            hint = row.FindName("hint")
            hint.Visibility = Visibility.Visible if hint.Text and not (custom or rename) else Visibility.Collapsed
            message = u""
            if rename:
                ws = choice.candidates[target.SelectedIndex] if target.SelectedIndex >= 0 else None
                message = rename_error(ws, rename_box.Text.strip(), renames, owners)
            elif custom:
                message = new_workset_error(box.Text.strip())
            error = row.FindName("name_error")
            error.Text = message
            error.Visibility = Visibility.Visible if message else Visibility.Collapsed
            if message:
                invalid.append(choice.file_name)
        if invalid:
            self.apply_button.IsEnabled = False
            self.preview.Text = u"Проверьте имя РН для связи «{}».".format(invalid[0])
            return
        links = sum(1 for choice, ws, name in self.selections() if ws is not None or name)
        datums = self.datum_count if self.assign_datums.IsChecked else 0
        pins = self.pin_count if self.pin_datums.IsChecked else 0
        if self.pin_links.IsChecked:
            pins += self.link_pin_count
        self.apply_button.IsEnabled = bool(links or datums or pins)
        self.preview.Text = u"Связей к переносу: {}   ·   Уровней и осей: {}   ·   Закрепить: {}".format(
            links, datums, pins)

    def confirm(self, sender, args):
        if self.apply_button.IsEnabled:
            self.DialogResult = True

    def selections(self):
        for choice, combo, box, row in self.rows:
            index = combo.SelectedIndex
            workset = choice.candidates[index - 1] if 0 < index <= len(choice.candidates) else None
            name = None
            if combo.SelectedItem == RENAME_ACTION:
                selected = row.FindName("rename_target").SelectedIndex
                if selected >= 0:
                    workset = choice.candidates[selected]
                    name = row.FindName("rename_name").Text.strip()
            elif index == combo.Items.Count - 1:
                name = box.Text.strip()
            elif index == len(choice.candidates) + 1:
                name = choice.create_name
            yield choice, workset, name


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
            summaries.append(u"{}: подходящий набор не найден".format(label))
            continue

        elements = FilteredElementCollector(doc).OfClass(element_class).WhereElementIsNotElementType()
        total = skipped = planned = 0
        for element in elements:
            total += 1
            if element.WorksetId == workset.Id:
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
        line = u"{}: перенести {} из {} в «{}»".format(label, planned, total, workset.Name)
        if skipped:
            line += u" (недоступно: {})".format(skipped)
        summaries.append(line)
    return assignments, summaries


def main():
    if not doc.IsWorkshared:
        forms.alert(u"Сопоставление РН доступно только в модели с совместной работой.",
                    title=u"Сопоставить РН")
        return

    report = EditorReport(doc)
    user_worksets = list(FilteredWorksetCollector(doc).OfKind(WorksetKind.UserWorkset))
    worksets_by_section = {}
    parking_worksets = []
    for ws in user_worksets:
        sections = get_sections(ws.Name)
        if sections == (u"АР паркинг",) or (not sections and PARKING_CODES.intersection(
                NAME_PART.findall(normalize_code(ws.Name)))):
            parking_worksets.append(ws)
        if LINK_WORKSET_MARKER.upper() not in ws.Name.upper():
            continue
        if len(sections) == 1:
            worksets_by_section.setdefault(sections[0], []).append(ws)

    choices_by_type = {}
    links_to_pin = []
    for link in FilteredElementCollector(doc).OfClass(RevitLinkInstance).ToElements():
        link_type = link.GetElementType()
        if link_type is None or link_type.IsNestedLink:
            continue
        if report.is_element_edited(link) or report.is_element_edited(link_type):
            continue
        if not link.Pinned:
            links_to_pin.append(link)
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
    summary = u""
    if report.edited_reports:
        summary += u"\nЗанятые элементы пропущены. Владельцы: " + u", ".join(report.edited_reports)
    if report.status_report:
        summary += u"\n" + report.status_report
    dialog = WorksetChoiceWindow(choices_by_type.values(), summary.strip(), u"\n".join(datum_summaries),
                                 len(datum_assignments), len(datums_to_pin), len(links_to_pin),
                                 sorted(parking_worksets, key=lambda ws: ws.Name))
    if not dialog.ShowDialog():
        return

    assignments = []
    planned_worksets = {}
    names_by_key = {}
    planned_renames = {}
    for choice, workset, name in dialog.selections():
        if workset is not None:
            assignments.extend((link, workset) for link in choice.links)
            if name:
                planned_renames[workset.Name] = (workset.Id, name)
        elif name:
            shared_name = names_by_key.setdefault(name.lower(), name)
            planned_worksets.setdefault(shared_name, []).extend(choice.links)
    if not dialog.assign_datums.IsChecked:
        datum_assignments = []
    if not dialog.pin_datums.IsChecked:
        datums_to_pin = []
    if not dialog.pin_links.IsChecked:
        links_to_pin = []
    if not (assignments or planned_worksets or datum_assignments or datums_to_pin or links_to_pin):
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
            set_link_ws(link, workset, workset.Name in planned_renames)
        for workset_id, new_name in planned_renames.values():
            WorksetTable.RenameWorkset(doc, workset_id, new_name)
        for param, workset in datum_assignments:
            # WorksetId — отдельный тип Revit API, не ElementId.
            if not param.Set(workset.Id.IntegerValue):
                raise Exception(u"Не удалось назначить рабочий набор «{}».".format(workset.Name))
        for element in datums_to_pin + links_to_pin:
            element.Pinned = True
    if transaction.status != TransactionStatus.Committed:
        forms.alert(u"Revit не подтвердил транзакцию. Изменения не применены.",
                    title=u"Сопоставить РН")


main()
