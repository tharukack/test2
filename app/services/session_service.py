class SessionManager:
    def __init__(self):
        self.sessions = {}

    def register(self, device_id, ws):
        self.sessions[device_id] = ws

    def unregister(self, device_id):
        self.sessions.pop(device_id, None)

    def get(self, device_id):
        return self.sessions.get(device_id)
