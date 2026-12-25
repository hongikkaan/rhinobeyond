using Rhino;
using Rhino.Commands;
using Rhino.Input;
using Rhino.Input.Custom;
using Rhino.UI;
using MessageBox = Eto.Forms.MessageBox;
using MessageBoxButtons = Eto.Forms.MessageBoxButtons;
using MessageBoxType = Eto.Forms.MessageBoxType;
using DialogResult = Eto.Forms.DialogResult;

namespace RhinoTerminal;

public sealed class OpenTerminalCommand : Command
{
    public override string EnglishName => "RhinoTerminal";
    protected override Result RunCommand(RhinoDoc doc, RunMode mode)
    {
        using var option = new GetOption();
        option.SetCommandPrompt("RhinoTerminal 실행 또는 패널 표시");
        var on = option.AddOption("On");
        var off = option.AddOption("Off");
        var toggle = option.AddOption("PanelToggle");
        if (option.Get() != GetResult.Option) return option.CommandResult();
        var selected = option.OptionIndex();
        if (selected == on) TerminalRuntime.Instance.Start();
        else if (selected == off)
        {
            if (mode == RunMode.Interactive && TerminalRuntime.Instance.Running)
            {
                var prompt = TerminalRuntime.Instance.HasActiveBinding
                    ? "현재 Rhino 문서에 Almond AI 연결이 활성 상태입니다. 터미널과 실행 중인 AI 세션을 종료할까요? 미완료 작업이 중단될 수 있습니다. Rhino 모델은 저장하거나 닫지 않습니다."
                    : "터미널과 이 터미널이 실행한 프로그램을 종료합니다. 미완료 작업은 중단됩니다. Rhino 모델은 저장하거나 닫지 않습니다.";
                if (MessageBox.Show(prompt, "RhinoTerminal Off", MessageBoxButtons.YesNo, MessageBoxType.Warning) != DialogResult.Yes)
                    return Result.Cancel;
            }
            TerminalRuntime.Instance.Stop();
        }
        else if (selected == toggle)
        {
            var id = typeof(TerminalPanel).GUID;
            if (Panels.IsPanelVisible(id)) Panels.ClosePanel(id);
            else Panels.OpenPanel(id);
        }
        return Result.Success;
    }
}
