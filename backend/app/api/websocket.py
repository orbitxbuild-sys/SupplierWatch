import json
from fastapi import WebSocket
from typing import List, Dict
from app.core.logging import get_logger

logger = get_logger("websocket")

class ConnectionManager:
    def __init__(self):
        # Maps client_id / customer_id to active WebSocket connections
        self.active_connections: Dict[str, List[WebSocket]] = {}

    async def connect(self, client_id: str, websocket: WebSocket):
        await websocket.accept()
        if client_id not in self.active_connections:
            self.active_connections[client_id] = []
        self.active_connections[client_id].append(websocket)
        logger.info(f"WebSocket client {client_id} connected. Active clients: {len(self.active_connections[client_id])}")

    def disconnect(self, client_id: str, websocket: WebSocket):
        if client_id in self.active_connections:
            if websocket in self.active_connections[client_id]:
                self.active_connections[client_id].remove(websocket)
            if not self.active_connections[client_id]:
                del self.active_connections[client_id]
        logger.info(f"WebSocket client {client_id} disconnected.")

    async def send_json(self, message: dict, websocket: WebSocket):
        await websocket.send_json(message)

    async def broadcast_to_customer(self, customer_id: str, message: dict):
        """
        Sends JSON message to all open WebSockets for a specific customer ID.
        """
        connections = self.active_connections.get(customer_id, [])
        if not connections:
            return
        
        logger.info(f"Broadcasting websocket message of type '{message.get('type')}' to customer {customer_id} ({len(connections)} active connections)")
        for websocket in list(connections):
            try:
                await websocket.send_json(message)
            except Exception as e:
                logger.warning(f"Failed to send websocket message, removing stale connection: {e}")
                self.disconnect(customer_id, websocket)

manager = ConnectionManager()
