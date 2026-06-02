"""
Gestionnaire de sessions KYC multiétapes (recto/verso/décision)
Stockage temporaire et orchestration du workflow de validation
"""

from typing import Dict, Optional
from datetime import datetime, timedelta
import uuid


class SessionKYC:
    """Représente une session KYC avec les phases recto/verso/décision."""
    
    def __init__(self, session_id: str = None):
        self.session_id = session_id or str(uuid.uuid4())
        self.created_at = datetime.now()
        self.expires_at = datetime.now() + timedelta(minutes=30)
        
        # Phase 1: RECTO
        self.recto_image = None
        self.recto_ocr = None
        self.recto_resultats = None
        
        # Phase 2: VERSO
        self.verso_image = None
        self.verso_ocr = None
        self.verso_resultats = None
        
        # Phase 3: DÉCISION GLOBALE
        self.coherence_resultats = None
        self.decision_finale = None
        
        self.phase_actuelle = 'init'
    
    def is_expired(self) -> bool:
        """Vérifie si la session a expiré."""
        return datetime.now() > self.expires_at
    
    def set_recto(self, image, ocr: Dict = None, resultats: Dict = None):
        """Enregistre les résultats du recto."""
        self.recto_image = image
        self.recto_ocr = ocr
        self.recto_resultats = resultats
        self.phase_actuelle = 'recto_ok'
    
    def set_verso(self, image, ocr: Dict = None, resultats: Dict = None):
        """Enregistre les résultats du verso."""
        self.verso_image = image
        self.verso_ocr = ocr
        self.verso_resultats = resultats
        self.phase_actuelle = 'verso_ok'
    
    def set_coherence(self, coherence_resultats: Dict, decision_finale: Dict):
        """Enregistre les résultats de cohérence et la décision finale."""
        self.coherence_resultats = coherence_resultats
        self.decision_finale = decision_finale
        self.phase_actuelle = 'decision_ok'
    
    def to_dict(self) -> Dict:
        """Retourne un dict sérialisable de la session."""
        return {
            'session_id': self.session_id,
            'phase_actuelle': self.phase_actuelle,
            'created_at': self.created_at.isoformat(),
            'expires_at': self.expires_at.isoformat(),
            'recto': {
                'resultats': self.recto_resultats,
                'ocr_present': bool(self.recto_ocr)
            } if self.recto_resultats else None,
            'verso': {
                'resultats': self.verso_resultats,
                'ocr_present': bool(self.verso_ocr)
            } if self.verso_resultats else None,
            'coherence': self.coherence_resultats,
            'decision_finale': self.decision_finale
        }


class GestionnaireSessionKYC:
    """Gère l'ensemble des sessions actives."""
    
    def __init__(self, max_sessions: int = 100):
        self.sessions: Dict[str, SessionKYC] = {}
        self.max_sessions = max_sessions
    
    def creer_session(self) -> str:
        """Crée et retourne l'ID d'une nouvelle session."""
        # Nettoyer les sessions expirées
        self._nettoyer_sessions_expirees()
        
        if len(self.sessions) >= self.max_sessions:
            raise RuntimeError(f"Trop de sessions actives (max {self.max_sessions})")
        
        session = SessionKYC()
        self.sessions[session.session_id] = session
        return session.session_id
    
    def recuperer_session(self, session_id: str) -> Optional[SessionKYC]:
        """Récupère une session par son ID."""
        session = self.sessions.get(session_id)
        if session and session.is_expired():
            del self.sessions[session_id]
            return None
        return session
    
    def _nettoyer_sessions_expirees(self):
        """Supprime les sessions expirées."""
        expired = [
            sid for sid, s in self.sessions.items()
            if s.is_expired()
        ]
        for sid in expired:
            del self.sessions[sid]
    
    def supprimer_session(self, session_id: str) -> bool:
        """Supprime une session."""
        if session_id in self.sessions:
            del self.sessions[session_id]
            return True
        return False


# Instance globale singleton
_gestionnaire_global = None


def get_gestionnaire_session() -> GestionnaireSessionKYC:
    """Retourne le gestionnaire global de sessions."""
    global _gestionnaire_global
    if _gestionnaire_global is None:
        _gestionnaire_global = GestionnaireSessionKYC()
    return _gestionnaire_global
