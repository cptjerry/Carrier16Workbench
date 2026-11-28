import FreeCADGui as Gui


class Carrier16Workbench(Workbench):
    MenuText = "Carrier 16 Punch"
    ToolTip = "Set up Carrier 16 punch jobs and preview the exported hit positions."

    def Initialize(self):
        import carrier16_commands
        commands = carrier16_commands.register()
        self.appendMenu("Carrier 16", commands)
        self.appendToolbar("Carrier 16", commands)

    def Activated(self):
        from carrier16_commands import preload_converter
        preload_converter()

    def GetClassName(self):
        return "Gui::PythonWorkbench"


Gui.addWorkbench(Carrier16Workbench())
