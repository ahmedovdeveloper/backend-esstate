from fastapi import APIRouter, HTTPException, Depends, status
from fastapi.security import HTTPBearer
from starlette.requests import Request
from pydantic import BaseModel, EmailStr, validator
from datetime import datetime, timedelta
from typing import Optional
import jwt
import uuid
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, VerificationError
from sqlalchemy.orm import Session
from ..models import User  # Импортируем существующую модель User
from ..database import get_db  # Импортируем функцию для получения сессии БД

# ============= CONFIGURATION =============
SECRET_KEY = "your-secret-key-change-this-in-production"  # Измени на безопасный ключ!
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 30

pwd_context = PasswordHasher()
security = HTTPBearer(auto_error=False)
router = APIRouter(prefix="/api/auth", tags=["auth"])


# ============= PYDANTIC MODELS =============
class UserCreate(BaseModel):
    """Модель для регистрации"""
    username: str
    email: EmailStr
    password: str
    name: str
    phone: Optional[str] = "+998 90 000-00-00"
    agency_name: Optional[str] = None

    @validator('password')
    def password_strong(cls, v):
        if len(v) < 8:
            raise ValueError('Пароль должен быть не менее 8 символов')
        return v
    
    @validator('username')
    def username_valid(cls, v):
        if len(v) < 3:
            raise ValueError('Имя пользователя должно быть не менее 3 символов')
        if not v.isalnum():
            raise ValueError('Имя пользователя может содержать только буквы и цифры')
        return v


class UserLogin(BaseModel):
    """Модель для входа"""
    email: EmailStr
    password: str


class UserResponse(BaseModel):
    """Модель ответа пользователя"""
    id: str
    username: str
    email: str
    name: str
    phone: str
    role: str
    agency_name: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


class TokenResponse(BaseModel):
    """Модель ответа с токеном"""
    access_token: str
    token_type: str
    user: UserResponse


class TokenData(BaseModel):
    """Данные из JWT токена"""
    email: str


# ============= UTILITY FUNCTIONS =============
def user_to_dict(user) -> dict:
    """
    Конвертирует объект User в словарь
    
    Args:
        user: Объект User из БД
        
    Returns:
        Словарь с данными пользователя
    """
    if not user:
        return None
    
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "name": user.name,
        "phone": user.phone,
        "role": user.role,
        "agency_name": user.agency_name,
        "created_at": user.created_at
    }


# ============= PASSWORD HASHING =============
def get_password_hash(password: str) -> str:
    """
    Хеширует пароль с использованием Argon2
    
    Args:
        password: Открытый пароль
        
    Returns:
        Хешированный пароль
    """
    return pwd_context.hash(password.strip())


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """
    Проверяет пароль
    
    Args:
        plain_password: Открытый пароль от пользователя
        hashed_password: Хешированный пароль из БД
        
    Returns:
        True если пароль верный, False иначе
    """
    try:
        pwd_context.verify(hashed_password, plain_password.strip())
        return True
    except VerifyMismatchError:
        return False
    except VerificationError:
        return False


# ============= JWT TOKENS =============
def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    """
    Создает JWT токен
    
    Args:
        data: Данные для кодирования
        expires_delta: Время жизни токена
        
    Returns:
        JWT токен
    """
    to_encode = data.copy()
    
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt


def verify_token(token: str) -> str:
    """
    Проверяет JWT токен
    
    Args:
        token: JWT токен
        
    Returns:
        Email пользователя из токена
        
    Raises:
        HTTPException: Если токен невалидный
    """
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        email: str = payload.get("sub")
        
        if email is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Невалидный токен"
            )
        
        token_data = TokenData(email=email)
        return token_data.email
        
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Токен истек"
        )
    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Невалидный токен"
        )


# ============= DEPENDENCIES =============
def get_token_from_request(request: Request) -> str:
    """
    Извлекает токен из заголовка Authorization
    
    Args:
        request: HTTP запрос
        
    Returns:
        JWT токен
        
    Raises:
        HTTPException: Если токен отсутствует
    """
    auth_header = request.headers.get("Authorization")
    
    if not auth_header:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Отсутствует Authorization заголовок"
        )
    
    try:
        scheme, token = auth_header.split()
        if scheme.lower() != "bearer":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Неверная схема аутентификации"
            )
        return token
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Неверный формат Authorization заголовка"
        )


async def get_current_user(request: Request, db: Session = Depends(get_db)):
    """
    Получает текущего пользователя из токена
    
    Args:
        request: HTTP запрос
        db: Сессия БД
        
    Returns:
        Пользователь из БД
    """
    token = get_token_from_request(request)
    email = verify_token(token)
    
    # Получаем пользователя из БД по email
    user = db.query(User).filter(User.email == email).first()
    
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Пользователь не найден"
        )
    
    return user


# ============= ROUTES =============
@router.post("/register", response_model=TokenResponse)
def register(user_in: UserCreate, db: Session = Depends(get_db)):
    """
    Регистрация нового пользователя
    """
    # Проверяем, существует ли пользователь с таким email
    existing_email = db.query(User).filter(User.email == user_in.email).first()
    if existing_email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Пользователь с таким email уже зарегистрирован"
        )
    
    # Проверяем, существует ли пользователь с таким username
    existing_username = db.query(User).filter(User.username == user_in.username).first()
    if existing_username:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Имя пользователя уже занято"
        )
    
    # Создаем нового пользователя
    db_user = User(
        id=str(uuid.uuid4()),
        username=user_in.username,
        email=user_in.email,
        name=user_in.name,
        phone=user_in.phone,
        agency_name=user_in.agency_name,
        hashed_password=get_password_hash(user_in.password),
        role="seeker"  # По умолчанию новый пользователь - seeker
    )
    
    db.add(db_user)
    db.commit()
    db.refresh(db_user)
    
    # Создаем токен
    access_token = create_access_token(data={"sub": db_user.email})
    
    user_response = UserResponse(
        id=db_user.id,
        username=db_user.username,
        email=db_user.email,
        name=db_user.name,
        phone=db_user.phone,
        role=db_user.role,
        agency_name=db_user.agency_name,
        created_at=db_user.created_at
    )
    
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": user_response
    }


@router.post("/login", response_model=TokenResponse)
def login(user_in: UserLogin, db: Session = Depends(get_db)):
    """
    Вход пользователя
    """
    # Ищем пользователя по email
    db_user = db.query(User).filter(User.email == user_in.email).first()
    
    if not db_user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Неверный email или пароль"
        )
    
    # Проверяем пароль
    if not verify_password(user_in.password, db_user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Неверный email или пароль"
        )
    
    # Создаем токен
    access_token = create_access_token(data={"sub": db_user.email})
    
    user_response = UserResponse(
        id=db_user.id,
        username=db_user.username,
        email=db_user.email,
        name=db_user.name,
        phone=db_user.phone,
        role=db_user.role,
        agency_name=db_user.agency_name,
        created_at=db_user.created_at
    )
    
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": user_response
    }


@router.get("/me", response_model=UserResponse)
async def get_me(current_user: User = Depends(get_current_user)):
    """
    Получает информацию о текущем пользователе
    """
    return UserResponse(
        id=current_user.id,
        username=current_user.username,
        email=current_user.email,
        name=current_user.name,
        phone=current_user.phone,
        role=current_user.role,
        agency_name=current_user.agency_name,
        created_at=current_user.created_at
    )


@router.post("/refresh-token", response_model=TokenResponse)
def refresh_token(request: Request, db: Session = Depends(get_db)):
    """
    Обновляет JWT токен
    """
    token = get_token_from_request(request)
    email = verify_token(token)
    db_user = db.query(User).filter(User.email == email).first()
    
    if not db_user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Пользователь не найден"
        )
    
    access_token = create_access_token(data={"sub": db_user.email})
    
    user_response = UserResponse(
        id=db_user.id,
        username=db_user.username,
        email=db_user.email,
        name=db_user.name,
        phone=db_user.phone,
        role=db_user.role,
        agency_name=db_user.agency_name,
        created_at=db_user.created_at
    )
    
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": user_response
    }


@router.post("/logout")
async def logout(current_user: User = Depends(get_current_user)):
    """
    Выход пользователя (клиент должен удалить токен)
    """
    return {"message": f"Пользователь {current_user.username} успешно вышел из системы"}