from VexoraBypassBot import Config

SUFFIX = Config.CMD_SUFFIX


class _BotCommands:
    def __init__(self):
        self.StartCommand = f"start{SUFFIX}"
        self.BypassCommand = [f"bypass{SUFFIX}", f"bp{SUFFIX}"]
        self.LogCommand = f"log{SUFFIX}"
        self.StatsCommand = f"stats{SUFFIX}"
        self.HelpCommand = f"help{SUFFIX}"
        self.RestartCommand = f"restart{SUFFIX}"
        self.BashCommand = f"bash{SUFFIX}"
        self.ShellCommand = f"shell{SUFFIX}"
        self.ApiKeyCommand = f"apikey{SUFFIX}"
        self.WatchCommand  = f"watch{SUFFIX}"
        self.SearchCommand = f"search{SUFFIX}"

    @property
    def ExecCommands(self):
        return [self.BashCommand, self.ShellCommand]


BotCommands = _BotCommands()
