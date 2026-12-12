class Plugin:
    def __init__(self, ctx):
        self.ctx = ctx
        ctx.add_action('显示待机桌宠', self.show_idle, action_id='companion.idle')

    def show_idle(self):
        self.ctx.app.set_pet_hidden(False)
