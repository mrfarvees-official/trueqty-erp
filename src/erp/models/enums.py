import enum


class AccountStatus(enum.Enum):
    active = "active"
    suspended = "suspended"

class CompanyStatus(enum.Enum):
    live = "live"
    stopped = "stopped"
    
class BranchStatus(enum.Enum): 
    live = "live"
    stopped = "stopped"
