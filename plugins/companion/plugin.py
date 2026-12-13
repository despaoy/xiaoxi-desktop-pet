from desktop_pet import platform_win
from desktop_pet.services.motion import CLIPS, MotionSchedule


class Plugin:
    def __init__(self, ctx):
        self.ctx = ctx
        self.motion = MotionSchedule()
        ctx.add_action('显示待机桌宠', self.show_idle, action_id='companion.idle')

        for name, (label, _) in CLIPS.items():
            ctx.add_action(label, lambda key=name: self.play(key),
                           action_id='companion.' + name,
                           enabled=lambda: bool(getattr(ctx.app, 'renderer', None)
                                                or getattr(ctx.app, 'background', False)))

    def play(self, name):
        app = self.ctx.app
        self.motion.manual(name)
        app.set_pet_hidden(False)
        host = getattr(app, 'renderer', None)
        if host and host.ready:
            host.state(clip=name)
        elif host:
            host.pending_clip = name

    def playback_started(self, name):
        self.motion.playback_started(name)

    def tick(self, now):
        self.respond()

    def respond(self, event=None):
        app = self.ctx.app
        host = getattr(app, 'renderer', None)
        if not host or not host.ready:
            return
        if getattr(app, 'pet_hidden', False):
            self.motion.suspend()
            return
        state = app.renderer_context()
        clip = self.motion.decide(state, platform_win.idle_seconds(), platform_win.unlocked(), event)
        if clip:
            host.state(clip=clip)

    def show_idle(self):
        self.play('idle')
