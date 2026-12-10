using SolidWorks.Interop.sldworks;

namespace Foamtools.SolidWorksAddin
{
    // A PropertyManager control and its value, kept by the page as the user changes it
    // (Page's OnTextboxChanged, OnNumberboxChanged, OnCheckboxCheck,
    // OnComboboxSelectionChanged), so that OK never reads the control: reading a text box
    // in OnClose crashed SOLIDWORKS (10 Dec 2026; see Page.OnClose). Reading the value gives
    // the kept one; setting it sets the control too. Control: for anything else (captions,
    // enabling), never while the page closes.

    /// <summary>A text box and its text.</summary>
    public sealed class TextField
    {
        public readonly IPropertyManagerPageTextbox Control;
        string text;

        internal TextField(IPropertyManagerPageTextbox control, string text)
        {
            Control = control;
            Text = text;
        }

        public string Text
        {
            get => text;
            set { text = value ?? ""; if (Control != null) Control.Text = text; }
        }

        internal void Changed(string value) => text = value ?? "";
    }

    /// <summary>A number box and its value.</summary>
    public sealed class NumberField
    {
        public readonly IPropertyManagerPageNumberbox Control;
        double value;

        internal NumberField(IPropertyManagerPageNumberbox control, double value)
        {
            Control = control;
            Value = value;
        }

        public double Value
        {
            get => value;
            set { this.value = value; if (Control != null) Control.Value = value; }
        }

        internal void Changed(double v) => value = v;
    }

    /// <summary>A check box and whether it is ticked.</summary>
    public sealed class CheckField
    {
        public readonly IPropertyManagerPageCheckbox Control;
        bool on;

        internal CheckField(IPropertyManagerPageCheckbox control, bool on)
        {
            Control = control;
            Checked = on;
        }

        public bool Checked
        {
            get => on;
            set { on = value; if (Control != null) Control.Checked = value; }
        }

        internal void Changed(bool v) => on = v;
    }

    /// <summary>A combo box and its selected item.</summary>
    public sealed class ComboField
    {
        public readonly IPropertyManagerPageCombobox Control;
        short selection;

        internal ComboField(IPropertyManagerPageCombobox control, short selection)
        {
            Control = control;
            CurrentSelection = selection;
        }

        public short CurrentSelection
        {
            get => selection;
            set { selection = value; if (Control != null) Control.CurrentSelection = value; }
        }

        internal void Changed(int item) => selection = (short)item;
    }
}
