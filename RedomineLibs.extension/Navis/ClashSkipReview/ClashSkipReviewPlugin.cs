using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using System.Windows.Forms;
using Autodesk.Navisworks.Api;
using Autodesk.Navisworks.Api.Clash;
using Autodesk.Navisworks.Api.Plugins;

namespace Redomine.NavisClashSkipReview
{
    [Plugin("Redomine.ClashSkipReview", "RDMN", DisplayName = "Проанализировать коллизии по отметкам Excel")]
    public sealed class ClashSkipReviewPlugin : AddInPlugin
    {
        private static readonly Regex ResultName = new Regex(@"^(?:(?:Clash|Коллизия|Конфликт|Пересечение|Столкновение)\s*[-_]?\s*)?[№#]?\s*(\d+)$", RegexOptions.IgnoreCase);

        public override int Execute(params string[] parameters)
        {
            try
            {
                var document = Autodesk.Navisworks.Api.Application.ActiveDocument;
                var data = document?.GetClash()?.TestsData;
                if (data == null) throw new InvalidOperationException("Откройте модель в Navisworks Manage.");
                string desktop = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
                using (var dialog = new OpenFileDialog { InitialDirectory = desktop, Filter = "Книга Excel (*.xlsx)|*.xlsx",
                    FileName = "Коллизии Ватутинки 2 04.12.xlsx" })
                {
                    if (dialog.ShowDialog() != DialogResult.OK) return 0;
                    var issues = new List<string>();
                    var sheets = Workbook.Read(dialog.FileName, issues);
                    var tests = data.Tests.OfType<ClashTest>().ToLookup(t => t.DisplayName.Trim(), StringComparer.OrdinalIgnoreCase);
                    var pending = new List<ClashResult>();
                    int reviewed = 0;
                    foreach (var sheet in sheets)
                    {
                        var matches = tests[sheet.Key].ToList();
                        if (matches.Count != 1)
                        {
                            issues.Add(sheet.Key + " — найдено тестов: " + matches.Count);
                            continue;
                        }
                        var results = Results(matches[0]).ToLookup(r => Number(r.DisplayName));
                        foreach (int id in sheet.Value)
                        {
                            var items = results[id].ToList();
                            if (items.Count != 1) issues.Add(sheet.Key + ", № " + id + " — найдено результатов: " + items.Count);
                            else if (items[0].Status == ClashResultStatus.Reviewed) reviewed++;
                            else pending.Add(items[0]);
                        }
                    }
                    if (pending.Count > 0)
                    {
                        using (var transaction = document.BeginTransaction("Проанализировать коллизии из Excel"))
                        {
                            foreach (var result in pending) data.TestsEditResultStatus(result, ClashResultStatus.Reviewed);
                            transaction.Commit();
                        }
                    }
                    MessageBox.Show("Изменено: " + pending.Count + "\nУже проанализировано: " + reviewed +
                        "\nЗамечаний: " + issues.Count + "\n" + string.Join("\n", issues.Take(12)), "Коллизии из Excel");
                }
                return 0;
            }
            catch (Exception ex)
            {
                MessageBox.Show(ex.Message, "Ошибка обработки коллизий", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 1;
            }
        }

        private static int Number(string name)
        {
            var match = ResultName.Match(name.Trim());
            return match.Success && int.TryParse(match.Groups[1].Value, out int id) ? id : -1;
        }

        private static IEnumerable<ClashResult> Results(GroupItem parent)
        {
            foreach (var child in parent.Children)
            {
                if (child is ClashResult result) yield return result;
                else if (child is ClashResultGroup group)
                    foreach (var nested in Results(group)) yield return nested;
            }
        }
    }
}
