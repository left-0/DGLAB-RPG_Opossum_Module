using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Web.Script.Serialization;
using System.Windows.Forms;

internal sealed class AudioRuleGenerator : Form
{
    private readonly HashSet<Tuple<string, string>> fileKeys = new HashSet<Tuple<string, string>>();
    private readonly ListView fileList;
    private readonly TextBox preview;
    private readonly Label status;
    private readonly Button generate;
    private readonly Button copy;
    private readonly Button remove;
    private readonly Button clear;

    [STAThread]
    private static void Main()
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new AudioRuleGenerator());
    }

    internal AudioRuleGenerator()
    {
        Text = "音频规则生成器";
        StartPosition = FormStartPosition.CenterScreen;
        AutoScaleMode = AutoScaleMode.Dpi;
        ClientSize = new Size(680, 560);
        MinimumSize = new Size(460, 390);
        Font = new Font("Microsoft YaHei UI", 10);
        BackColor = Color.FromArgb(244, 247, 250);

        var layout = new TableLayoutPanel
        {
            Dock = DockStyle.Fill, Padding = new Padding(16), ColumnCount = 1, RowCount = 5
        };
        layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        layout.RowStyles.Add(new RowStyle(SizeType.Percent, 40));
        layout.RowStyles.Add(new RowStyle(SizeType.Percent, 60));
        layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));

        var dropArea = new Label
        {
            Text = "将文件拖到此窗口，可分多次添加",
            AutoSize = true,
            Dock = DockStyle.Fill,
            Padding = new Padding(12, 16, 12, 16),
            Margin = new Padding(0, 0, 0, 12),
            TextAlign = ContentAlignment.MiddleCenter,
            ForeColor = Color.FromArgb(25, 66, 112),
            BackColor = Color.FromArgb(227, 239, 252)
        };
        fileList = new ListView
        {
            AccessibleName = "已添加的文件", Dock = DockStyle.Fill, Margin = new Padding(0, 0, 0, 12),
            View = View.Details, FullRowSelect = true, HideSelection = false, HeaderStyle = ColumnHeaderStyle.Nonclickable
        };
        var nameColumn = fileList.Columns.Add("文件名（无后缀）", 360);
        var directoryColumn = fileList.Columns.Add("上级目录", 150);
        fileList.ClientSizeChanged += (sender, e) =>
            nameColumn.Width = Math.Max(120, fileList.ClientSize.Width - directoryColumn.Width - SystemInformation.VerticalScrollBarWidth - 2);
        preview = new TextBox
        {
            AccessibleName = "生成的 JSON", Dock = DockStyle.Fill, Margin = new Padding(0),
            Multiline = true, ReadOnly = true, WordWrap = false, ScrollBars = ScrollBars.Both,
            Font = new Font("Consolas", 11), BackColor = Color.White
        };
        status = new Label
        {
            AutoSize = true, Dock = DockStyle.Fill, Margin = new Padding(0, 12, 0, 8)
        };
        var footer = new FlowLayoutPanel
        {
            AutoSize = true, Dock = DockStyle.Fill, Margin = new Padding(0), WrapContents = false
        };
        generate = new Button { Text = "生成 JSON", AutoSize = true, Margin = new Padding(0, 0, 8, 0) };
        copy = new Button { Text = "复制 JSON", AutoSize = true, Margin = new Padding(0, 0, 8, 0) };
        remove = new Button { Text = "移除选中", AutoSize = true, Margin = new Padding(0, 0, 8, 0) };
        clear = new Button { Text = "清空", AutoSize = true, Margin = new Padding(0) };
        generate.Click += GenerateJson;
        copy.Click += CopyJson;
        remove.Click += RemoveSelectedFiles;
        clear.Click += ClearFiles;
        fileList.SelectedIndexChanged += (sender, e) => remove.Enabled = fileList.SelectedItems.Count > 0;
        fileList.KeyDown += (sender, e) =>
        {
            if (e.KeyCode == Keys.Delete)
            {
                remove.PerformClick();
                e.SuppressKeyPress = true;
            }
        };
        footer.Controls.AddRange(new Control[] { generate, copy, remove, clear });
        layout.Controls.Add(dropArea, 0, 0);
        layout.Controls.Add(fileList, 0, 1);
        layout.Controls.Add(preview, 0, 2);
        layout.Controls.Add(status, 0, 3);
        layout.Controls.Add(footer, 0, 4);
        Controls.Add(layout);

        foreach (var target in new Control[] { this, layout, dropArea, fileList, preview, status, footer, generate, copy, remove, clear })
        {
            target.AllowDrop = true;
            target.DragEnter += OnFilesDragged;
            target.DragDrop += OnFilesDropped;
        }
        UpdatePendingFiles();
    }

    private static void OnFilesDragged(object sender, DragEventArgs e)
    {
        e.Effect = e.Data.GetDataPresent(DataFormats.FileDrop) && (e.AllowedEffect & DragDropEffects.Copy) != 0
            ? DragDropEffects.Copy : DragDropEffects.None;
    }

    private void OnFilesDropped(object sender, DragEventArgs e)
    {
        var paths = e.Data.GetData(DataFormats.FileDrop) as string[];
        if (paths == null)
            return;

        int initialCount = fileList.Items.Count;
        int duplicates = 0;
        int skipped = 0;
        fileList.BeginUpdate();
        try
        {
            foreach (var path in paths)
            {
                if (File.Exists(path))
                {
                    var directory = Directory.GetParent(path);
                    var fileName = Path.GetFileNameWithoutExtension(path);
                    if (directory != null && directory.Parent != null && fileName.Length > 0)
                    {
                        var key = Tuple.Create(directory.Name, fileName);
                        if (fileKeys.Add(key))
                        {
                            var item = new ListViewItem(new[] { fileName, directory.Name }) { Tag = key };
                            fileList.Items.Add(item);
                        }
                        else
                        {
                            duplicates++;
                        }
                        continue;
                    }
                }
                skipped++;
            }
        }
        finally
        {
            fileList.EndUpdate();
        }

        if (fileList.Items.Count > initialCount)
        {
            UpdatePendingFiles();
            fileList.EnsureVisible(fileList.Items.Count - 1);
        }

        status.Text = string.Format("已加入 {0} 个文件。", fileList.Items.Count);
        if (duplicates > 0)
            status.Text += string.Format("重复 {0} 项。", duplicates);
        if (skipped > 0)
            status.Text += string.Format("跳过 {0} 项。", skipped);
    }

    private void UpdatePendingFiles()
    {
        preview.Clear();
        generate.Enabled = fileList.Items.Count > 0;
        clear.Enabled = generate.Enabled;
        remove.Enabled = fileList.SelectedItems.Count > 0;
        copy.Enabled = false;
        status.Text = string.Format("已加入 {0} 个文件。", fileList.Items.Count);
    }

    private void GenerateJson(object sender, EventArgs e)
    {
        int rules;
        preview.Text = CreateJson(out rules);
        preview.Select(0, 0);
        preview.ScrollToCaret();
        copy.Enabled = true;
        status.Text = string.Format("已生成 {0} 条规则，包含 {1} 个文件名。", rules, fileList.Items.Count);
    }

    private void RemoveSelectedFiles(object sender, EventArgs e)
    {
        foreach (var item in fileList.SelectedItems.Cast<ListViewItem>().ToArray())
        {
            fileKeys.Remove((Tuple<string, string>)item.Tag);
            fileList.Items.Remove(item);
        }
        UpdatePendingFiles();
        fileList.Focus();
    }

    private void ClearFiles(object sender, EventArgs e)
    {
        fileList.Items.Clear();
        fileKeys.Clear();
        UpdatePendingFiles();
    }

    private void CopyJson(object sender, EventArgs e)
    {
        try
        {
            Clipboard.SetDataObject(preview.Text, true, 5, 50);
            status.Text = "已复制 JSON。";
        }
        catch (ExternalException)
        {
            status.Text = "剪贴板暂时不可用，请重试。";
        }
    }

    private string CreateJson(out int rules)
    {
        var serializer = new JavaScriptSerializer();
        var blocks = new List<string>();
        var files = fileList.Items.Cast<ListViewItem>().Select(item => (Tuple<string, string>)item.Tag);
        foreach (var group in files.GroupBy(file => file.Item1, file => file.Item2, StringComparer.Ordinal))
        {
            var block = new StringBuilder();
            block.AppendLine("    {");
            block.AppendLine("      \"channel\": \"AB\",");
            block.AppendLine("      \"intensity\": 7,");
            block.AppendLine("      \"cooldownMs\": 0,");
            block.AppendLine("      \"priority\": 10,");
            block.AppendLine("      \"enabled\": true,");
            block.AppendLine("      \"waveformLoop\": \"loop\",");
            block.AppendLine("      \"name\": \"导入\",");
            block.AppendLine("      \"source\": \"audio\",");
            block.AppendLine("      \"audioKind\": " + serializer.Serialize(group.Key) + ",");
            block.AppendLine("      \"audioName\": [");
            block.AppendLine(string.Join("," + Environment.NewLine,
                group.Select(name => "        " + serializer.Serialize(name))));
            block.AppendLine("      ],");
            block.AppendLine("      \"durationMs\": \"s-d\",");
            block.AppendLine("      \"waveformId\": \"auto\"");
            block.Append("    }");
            blocks.Add(block.ToString());
        }

        rules = blocks.Count;
        if (rules == 0)
            return "{\"rules\": []}";

        return string.Join(Environment.NewLine, "{", "  \"rules\": [",
            string.Join("," + Environment.NewLine, blocks), "  ]", "}");
    }
}
