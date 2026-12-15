# -*- coding: utf-8 -*-
"""Открытие моделей Revit Server с выбором пользовательских рабочих наборов."""

import os
import tempfile
from collections import OrderedDict

from Autodesk.Revit.Exceptions import OperationCanceledException
from pyrevit import DB, HOST_APP, forms, framework
from System import Action, Array, Environment, String
from System.Collections.Generic import List
from System.IO import Directory
from System.Windows import Thickness
from System.Windows.Threading import DispatcherPriority

from server_catalog import INITIAL_FOLDER_KEYWORDS, contents, find_models, load_catalog, matches_project
from server_catalog import parse_path, rsn_path, scan_models


TITLE = u"Умное открытие"
OPENING_MODES = (u"Без рабочих наборов", u"Выбрать рабочие наборы")
WORKSET_SELECTION_MODE = 1
DEFAULT_CLOSED_KEYWORDS = (u"Связи", u"Связь", u"Связанный")
ALL_FOLDERS = u"Все папки"
INITIAL_FOLDERS_LABEL = u", ".join(keyword.upper() for keyword in INITIAL_FOLDER_KEYWORDS)
COMMAND_DIR = os.path.dirname(__file__)
CATALOG = os.path.join(COMMAND_DIR, "local_data", "projects.json")


def set_opening_options(window, mode_index, detach):
    window.OpeningMode.ItemsSource = Array[String](OPENING_MODES)
    window.OpeningMode.SelectedIndex = mode_index
    window.DetachModel.Content = u"Отсоединить модель и сохранить рабочие наборы"
    window.DetachModel.IsChecked = detach


class ObjectPicker(forms.WPFWindow):
    def __init__(self, catalog, current):
        forms.WPFWindow.__init__(self, os.path.join(COMMAND_DIR, "ObjectPicker.xaml"))
        set_opening_options(self, WORKSET_SELECTION_MODE, False)
        self.Title = u"{} — Revit {}".format(TITLE, current)
        self.rows = sorted(catalog, key=lambda row: (row[0] != current, row[2].lower(), row[0], row[1]))
        self.visible_rows = []
        self.project = None
        self.path = None
        self.ObjectFilter.TextChanged += self.filter_objects
        self.ExactPath.TextChanged += self.update_action
        self.Objects.SelectionChanged += self.update_action
        self.Objects.MouseDoubleClick += self.accept
        self.ContinueButton.Click += self.accept
        self.filter_objects(None, None)
        self.ObjectFilter.Focus()

    def filter_objects(self, sender, args):
        terms = self.ObjectFilter.Text.lower().split()
        self.visible_rows = []
        labels = []
        for row in self.rows:
            version, host, project = row
            label = u"{}  |  Revit {}  |  {}".format(project, version, host)
            if all(term in label.lower() for term in terms):
                self.visible_rows.append(row)
                labels.append(label)
        self.Objects.ItemsSource = Array[String](labels)
        if self.rows:
            self.StatusText.Text = u"Найдено объектов: {}".format(len(labels)) if labels else u"Объекты не найдены."
        else:
            self.StatusText.Text = u"Локальный справочник недоступен. Можно указать точный RSN-путь."
        self.update_action(None, None)

    def update_action(self, sender, args):
        exact = bool(self.ExactPath.Text.strip())
        self.Objects.IsEnabled = not exact
        self.ContinueButton.Content = u"Далее" if exact else u"Найти модели"
        self.ContinueButton.IsEnabled = exact or self.Objects.SelectedIndex >= 0

    def accept(self, sender, args):
        value = self.ExactPath.Text.strip()
        if value:
            try:
                self.path = parse_path(value)
            except ValueError as error:
                forms.alert(unicode(error), title=TITLE)
                self.ExactPath.Focus()
                return
        elif self.Objects.SelectedIndex >= 0:
            self.project = self.visible_rows[self.Objects.SelectedIndex]
        else:
            return
        self.DialogResult = True


def version_message(current, available):
    return u"Сейчас запущен Revit {}. Версия объекта по данным поиска — Revit {}.".format(
        current, u" / ".join(sorted(set(available))))


class ModelPicker(forms.SelectFromList):
    def __init__(self, host, version, project, paths, remaining, root_models, mode_index, detach):
        self.host = host
        self.version = version
        self.project = project
        self.remaining = remaining
        self.root_models = root_models
        self.items_by_path = {}
        self.add_paths(paths)
        forms.SelectFromList.__init__(
            self, self.groups(), title=u"{} — папки {}".format(project, INITIAL_FOLDERS_LABEL),
            width=920, height=610, multiselect=True, return_all=True,
            sort_groups="unsorted", default_group=ALL_FOLDERS,
            group_selector_title=u"Папка", button_name=u"Продолжить",
            resetfunc=self.load_remaining if remaining or root_models else None)
        self.reset_b.Content = u"Загрузить остальные папки"
        self.reset_b.Width = 205
        self.select_b.IsEnabled = bool(self.items_by_path)
        controls = framework.Controls
        self.OpeningMode = controls.ComboBox()
        self.OpeningMode.Padding = Thickness(6, 4, 6, 4)
        self.DetachModel = controls.CheckBox()
        self.DetachModel.Margin = Thickness(0, 8, 0, 0)
        set_opening_options(self, mode_index, detach)

        label = controls.Label()
        label.Content = u"Режим открытия"
        label.Target = self.OpeningMode
        label.Padding = Thickness(0, 0, 0, 5)
        options = controls.StackPanel()
        options.Margin = Thickness(0, 12, 0, 0)
        options.Children.Add(label)
        options.Children.Add(self.OpeningMode)
        options.Children.Add(self.DetachModel)
        footer = self.select_b.Parent
        footer.Children.Insert(footer.Children.IndexOf(self.select_b), options)

    def add_paths(self, paths):
        for path in paths:
            if path not in self.items_by_path:
                self.items_by_path[path] = forms.TemplateListItem(path)

    def groups(self):
        items = []
        groups = OrderedDict([(ALL_FOLDERS, items)])
        for path in sorted(self.items_by_path, key=lambda value: tuple(value.lower().rsplit(u"/", 1))):
            folder = path.rsplit(u"/", 1)[0][6:]
            item = self.items_by_path[path]
            items.append(item)
            groups.setdefault(folder, []).append(item)
        return groups

    def load_remaining(self, _):
        paths, errors, self.remaining = scan_models(self.host, self.version, self.remaining)
        self.add_paths(paths | self.root_models)
        self.root_models.clear()
        self.ctx_groups_active = self._get_active_ctx_group()
        self._context = self.groups()
        self._prepare_context()
        self._list_options(option_filter=self.search_tb.Text)
        self.Title = u"{} — выбор моделей".format(self.project)
        self.select_b.IsEnabled = bool(self.items_by_path)
        if not self.remaining:
            self.hide_element(self.reset_b)
        if errors:
            forms.alert(u"Часть папок не удалось проверить.\n\n" + u"\n".join(errors), title=TITLE)
        elif not self.items_by_path:
            forms.alert(u"В папках объекта модели не найдены.", title=TITLE)


def choose_models(row, current, mode_index, detach):
    version, host, project = row
    if current != version:
        raise ValueError(version_message(current, [version]))
    query = project.split(u" (", 1)[0]
    try:
        paths, errors, remaining, root_models = find_models(host, version, project, query)
    except Exception as error:
        raise ValueError(u"Не удалось прочитать список моделей для «{}» на {}.\n\n{}".format(
            project, host, unicode(error)))
    if not (paths or remaining or root_models):
        message = [u"Для «{}» на {} модели не найдены.".format(project, host)]
        raise ValueError(u"\n\n".join(message + errors))
    if errors:
        forms.alert(u"Часть папок не удалось проверить.\n\n" + u"\n".join(errors), title=TITLE)

    picker = ModelPicker(host, version, project, paths, remaining, root_models, mode_index, detach)
    if not paths:
        picker.Title = u"{} — в папках {} модели не найдены".format(project, INITIAL_FOLDERS_LABEL)
    picker.ShowDialog()
    if picker.response is None:
        return [], mode_index, detach
    selected = [item.unwrap() for item in picker.groups()[ALL_FOLDERS] if item.checked]
    return selected, picker.OpeningMode.SelectedIndex, bool(picker.DetachModel.IsChecked)


def versions_for_folder(host, folder, catalog):
    return {version for version, server, project in catalog
            if server.lower() == host.lower() and matches_project(folder, project)}


def exact_model_versions(host, parts, current, catalog):
    versions = {version for version, _, _ in catalog}
    found = []
    for version in sorted(versions - {current}):
        try:
            data = contents(host, version, parts[:-1])
        except Exception:
            continue
        if any(model["Name"].lower() == parts[-1].lower() for model in data["Models"] or []):
            found.append(version)
    return found


def choose_workset_ids(source_path, path):
    previews = DB.WorksharingUtils.GetUserWorksetInfo(source_path)
    closed_keywords = tuple(keyword.lower() for keyword in DEFAULT_CLOSED_KEYWORDS)
    items = [
        forms.TemplateListItem(
            preview, name_attr="Name",
            checked=not any(keyword in preview.Name.lower() for keyword in closed_keywords))
        for preview in sorted(previews, key=lambda preview: preview.Name.lower())
    ]
    if not items:
        return []
    selection = forms.SelectFromList.show(
        items, multiselect=True, return_all=True,
        title=u"Рабочие наборы — {}".format(path.rsplit(u"/", 1)[-1]),
        button_name=u"Открыть модель", width=680)
    if selection is None:
        return None
    return [item.unwrap().Id for item in selection if item.checked]


def open_model(path, detach, select_worksets, opening_message):
    source_path = DB.ModelPathUtils.ConvertUserVisiblePathToModelPath(path)
    selected_ids = choose_workset_ids(source_path, path) if select_worksets else []
    if selected_ids is None:
        return False

    options = DB.OpenOptions()
    worksets = DB.WorksetConfiguration(DB.WorksetConfigurationOption.CloseAllWorksets)
    local_folder = None
    try:
        if selected_ids:
            ids = List[DB.WorksetId]()
            for workset_id in selected_ids:
                ids.Add(workset_id)
            worksets.Open(ids)
        options.SetOpenWorksetsConfiguration(worksets)
        target_path = source_path
        if detach:
            options.DetachFromCentralOption = DB.DetachFromCentralOption.DetachAndPreserveWorksets
        else:
            for document in HOST_APP.app.Documents:
                if document.IsLinked or not document.IsWorkshared or document.IsDetached:
                    continue
                central = document.GetWorksharingCentralModelPath()
                if not central:
                    continue
                central_path = DB.ModelPathUtils.ConvertModelPathToUserVisiblePath(central)
                if central_path.lower() == path.lower():
                    raise ValueError(u"Эта модель уже открыта в текущем сеансе Revit.")
            root = os.path.join(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                                "Redomine", "SmartOpen")
            Directory.CreateDirectory(root)
            local_folder = tempfile.mkdtemp(dir=root)
            local_file = os.path.join(local_folder, path.rsplit(u"/", 1)[-1])
            target_path = DB.ModelPathUtils.ConvertUserVisiblePathToModelPath(local_file)
        with forms.WarningBar(title=opening_message) as bar:
            # Дать WPF отрисовать плашку до блокирующего вызова Revit API.
            bar.Dispatcher.Invoke(Action(lambda: None), DispatcherPriority.Background)
            if not detach:
                DB.WorksharingUtils.CreateNewLocal(source_path, target_path)
            HOST_APP.uiapp.OpenAndActivateDocument(target_path, options, False)
        return True
    finally:
        options.Dispose()
        worksets.Dispose()
        if local_folder:
            try:
                # Удаление выполняется только для пустого каталога.
                os.rmdir(local_folder)
            except OSError:
                pass


def main():
    current = unicode(HOST_APP.app.VersionNumber)
    try:
        catalog = load_catalog(CATALOG)
    except (IOError, ValueError, KeyError, TypeError):
        catalog = []

    picker = ObjectPicker(catalog, current)
    if not picker.ShowDialog():
        return
    mode_index = picker.OpeningMode.SelectedIndex
    detach = bool(picker.DetachModel.IsChecked)
    exact = picker.path is not None
    if exact:
        host, parts = picker.path
        known = versions_for_folder(host, parts[0], catalog)
        if known and current not in known:
            # Справочник может отставать от фактического переноса объекта.
            try:
                data = contents(host, current, parts[:-1])
                exists = any(item["Name"].lower() == parts[-1].lower()
                             for item in data["Models"] or [])
            except Exception:
                exists = False
            if not exists:
                raise ValueError(version_message(current, known))
        paths = [rsn_path(host, parts)]
    else:
        paths, mode_index, detach = choose_models(picker.project, current, mode_index, detach)
    if not paths:
        return

    select_worksets = mode_index == WORKSET_SELECTION_MODE
    opening_message = u"Открытие модели — {}".format(OPENING_MODES[mode_index])
    if detach:
        opening_message += u" · Отсоединение с сохранением рабочих наборов"
    failures = []
    opened_count = 0
    for path in paths:
        try:
            if open_model(path, detach, select_worksets, opening_message):
                opened_count += 1
            else:
                failures.append(u"{}\nВыбор рабочих наборов отменён.".format(path))
        except OperationCanceledException:
            failures.append(u"{}\nОткрытие отменено.".format(path))
        except Exception as error:
            message = unicode(error)
            if exact and not isinstance(error, ValueError):
                versions = exact_model_versions(host, parts, current, catalog)
                if versions:
                    message = u"{}\n{}".format(version_message(current, versions), message)
            failures.append(u"{}\n{}".format(path, message))
    if failures:
        forms.alert(u"Открыто {} из {}.\n\n{}".format(
            opened_count, len(paths), u"\n\n".join(failures)), title=TITLE)


if __name__ == "__main__":
    try:
        main()
    except ValueError as error:
        forms.alert(unicode(error), title=TITLE)
